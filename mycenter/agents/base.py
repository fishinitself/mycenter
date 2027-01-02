"""AG-2, AG-3 (#261): what every agent gives the board. Three things are kept apart: the agent (Claude, Codex) that does
the work, its host (a terminal tab, its desktop app, the board's own server) and the helper model that writes recaps,
checks and hand-offs (services/connections.helper). What an agent can do depends on its host: the board offers an
action only where the session's agent and host can do it (CAPABILITIES)."""
import abc, threading, time

from ..settings import i18n


class Unsure(i18n.UserError):
    """ASG-22: a send that may have gone (a timeout, a lost answer): neither delivered nor refused, as far as the board
    can tell."""

# AG-3: the actions the board may offer for a session
CAPABILITIES = frozenset({
    "focus",       # bring the session forward (its tab, its app)
    "new",         # start a new session
    "resume",      # open a closed session again
    "fork",        # a new session from a session's conversation
    "send",        # give a live session a text (typed when it is idle, or queued by the agent itself)
    "send_later",  # the text waits for the end of the session's turn (a desktop app's hook)
    "close",       # end the session (close its tab)
    "leave",       # take it off the board, the agent keeps it (a desktop app's session)
    "rename",      # name the session
    "color",       # color the session
    "compact",     # compact its conversation
    "model",       # change its model and effort
    "handover",    # AG-3 (#627): a new session with a hand-off written from its conversation
})


# AG-7 (#332): the stages of a session's life the board shows it in; each agent's sessions are checked in every one
STAGES = (
    "live",     # on the board: its card, its status, its last words
    "earlier",  # closed: in a task's or a pull request's earlier sessions, opened again from there
    "archive",  # closed: in the archive's list
    "search",   # its conversation found by search (PANE-12)
    "off",      # #444: its agent turned off: not on the board, not read, nothing offered for it
)

CATALOG_TTL = 86400  # AG-9 (#462): an agent's model list is asked again after a day (a failed ask, in ten minutes)
PLACES = ("app", "iterm", "terminal", "tmux")  # AG-6 (#299): where an agent's new sessions can open: its app or a terminal


class Agent(abc.ABC):
    name = ""   # the id the board stores ("claude")
    label = ""  # its name on the page ("Claude")
    places = PLACES  # AG-6: where its sessions can open; the terminals are the board's drivers, alike for every agent

    def on(self):
        """AG-1, CX-1 (#444): the agent is on the board: its sessions shown and read, new work and the helper may go to
        it."""
        return True

    def open_in(self):
        """AG-6: where its new and resumed sessions open (one of `places`): its own setting."""
        return "iterm"

    def app_installed(self):
        """AG-6: its desktop app is on this machine."""
        return False

    def forget(self):
        """#857: the next look at its live sessions asks its source again, not a copy kept for a few seconds (a removal
        is decided on it)."""

    def blind(self):
        """AG-10 (#766): its list of live sessions is not known now (its source did not answer): a session missing from
        it may still run, and nothing irreversible follows from its absence."""
        return False

    @abc.abstractmethod
    def live_sessions(self, index):
        """The agent's live sessions, as the board shows them: {entry, pid, tty, host, status, ...}."""

    @abc.abstractmethod
    def capabilities(self, host):
        """AG-3: the actions (CAPABILITIES) a session of this agent on that host allows."""

    @abc.abstractmethod
    def launch(self, cwd, name=None, prompt=None, resume=None, fork=False, session_id=None, model=None, effort=None, color=None):
        """Start a session (or resume / fork one); its id, or None when the host does not tell it (a desktop app)."""

    @abc.abstractmethod
    def send(self, sid, texts):
        """Give a live session texts, one after the other, when it can take them."""

    def queue_in(self, st, sid, texts, asg=None):
        """ASG-15: queue the texts in the board's own state (inside update_state), so a hand-over is recorded with them
        in one write: True when this agent's queue is the board's; else False, and send() gives them."""
        return False

    change_needs_tab = True  # its changes are typed into the session's terminal tab
    reopens = True  # the power switch can open its sessions again (they are in the board's archive)

    def change(self, sid, name=None, color=None, model=None, effort=None, compact=False):
        """AG-3, AG-4: rename, color, set the model or effort, compact a live session, in the agent's own way; the
        list of what was asked of it."""
        return []

    def focus(self, session):
        """Bring a live session forward: its terminal tab; "ok", or "notfound"."""
        from ..sessions import actions
        return actions.focus(session["tty"]) if session.get("tty") else "notfound"

    def in_app(self):
        """New and resumed sessions open in the agent's desktop app, not a terminal tab."""
        return self.open_in() == "app"

    def wait_open(self, sid, since, timeout=20):
        """The desktop app shows the session (opened by a link at `since`): True, or False after timeout."""
        return True

    def leave(self, sid):
        """Take a desktop app's session off the board; the app keeps it."""

    def closed_entries(self, rx):
        """AG-1 (#333): its closed sessions the board's index does not read itself, {id: Entry with its agent}; the
        default agent's are the index's own (Claude's transcripts)."""
        return {}

    def closed_capabilities(self):
        """AG-3 (#333): what the board offers for one of its closed sessions."""
        return frozenset({"resume", "fork", "rename", "handover"})

    def helper(self):
        """CX-13: the helper model that may read this agent's conversations (recaps, close notes): its own vendor's;
        None when there is none."""
        return None

    @property
    def helper_reads(self):
        """AG-2: its conversations may go to a helper model: its own (CX-13)."""
        return self.helper() is not None

    def tail(self, path, chars):
        """The end of a session's conversation as text for the helper (recaps); "" when unreadable."""
        return ""

    def transcript(self, session, index):
        """The file of a live session's conversation; None when unknown."""
        return (session.get("entry") or {}).get("path")

    def plugin_root(self):
        """CX-12: the folder of the board's plugin as this agent installed it (its skills, its tools, its config
        guard); None when it is not installed."""
        return None

    def read_models(self):
        """AG-9 (#462): the agent's own models, asked of it: {"models": [{value, name, main, efforts, effort}],
        "efforts": the efforts of its default model, "effort": that model's default}; None when it cannot tell."""
        return None

    def catalog(self, wait=False):
        """AG-9 (#462): read_models, kept a day; a stale or missing one is read again in the background (wait: here).
        None until it is read, or when the agent cannot tell: the page then offers the built-in lists."""
        c = self.__dict__.setdefault("_catalog", {"at": 0.0, "value": None, "reading": False})
        lock = self.__dict__.setdefault("_catalog_lock", threading.Lock())
        with lock:
            fresh = time.time() - c["at"] < CATALOG_TTL
            start = not fresh and not c["reading"]
            if start:
                c["reading"] = True
        if start:
            def read():
                try:
                    v = self.read_models()
                except Exception:
                    v = None
                with lock:
                    c.update(at=time.time() if v else time.time() - CATALOG_TTL + 600, value=v or c["value"], reading=False)
            if wait:
                read()
            else:
                threading.Thread(target=read, daemon=True).start()
        return c["value"]

    def setup_ready(self):
        """CX-12: the board's setup sessions may go to this agent: its plugin is installed and the guard that keeps the
        config's passwords from the session runs there."""
        return self.setup_missing() is None

    def setup_missing(self):
        """CX-12 (#303): what keeps the board's setup sessions from this agent: "off", "no_plugin" (the board's plugin
        is not installed in it), "no_guard" (its config guard does not run there yet); None when nothing does."""
        return "no_plugin"
