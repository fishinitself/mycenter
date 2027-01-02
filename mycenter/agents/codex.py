"""CX-1..CX-10 (#263, #267): Codex as the board's second agent: its live sessions with their status, going to them,
giving them texts (Codex's queue), starting and resuming them. Its threads come from Codex's app-server (services.connections.codex): through the daemon of its
command line when that runs (live statuses), else through a child of the board's own; what each says from its rollout
file (sessions.codexlog)."""
import json
import os, pathlib, re, shlex, subprocess, threading, time, uuid
import urllib.parse
from glob import escape as glob_escape

from ..services import connections
from ..services.kinds.codex import CodexError
from ..settings import config, i18n
from ..sessions import actions, codexlog, history, ops, tails
from . import base
from .base import Agent

LIST_TTL = 5          # the thread list and the terminals, asked at most this often
KEEP = 1800           # AG-10 (#766): while Codex does not answer, its last list stands in for at most this long
DESKTOP = "Codex Desktop"
OWN = history.CODEX_OWN   # CX-3: the board's own clients (kinds/codex.py CodexServer.NAME, the spikes)
FOR_AGENT = history.CODEX_FOR_AGENT  # CX-3 (#429): Codex run for another agent's session (the Codex plugin of Claude Code)


def _iso(t):
    """A time as the board's entries keep it (an ISO string, as Claude's transcripts give it)."""
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(t)) if t else None


def _args(cmd):
    try:
        return shlex.split(cmd or "")
    except ValueError:
        return (cmd or "").split()


def _verb(cmd):
    """CX-6a (#812): what a command line says of its thread: ("resume", id) runs that thread; ("fork", id) runs a new
    thread made from id (the id is its parent's, not its own); (None, None) says nothing."""
    args = _args(cmd)
    for i, a in enumerate(args):
        if a in ("resume", "fork"):
            rest = [x for x in args[i + 1:] if not x.startswith("-")]
            return (a, rest[0]) if rest else (a, None)
    return None, None


def _folder(proc):
    """CX-6: where a command line session works: its -C/--cd, else the process's folder."""
    a = _args(proc[4])
    for i, x in enumerate(a[:-1]):
        if x in ("-C", "--cd"):
            return os.path.join(proc[2] or "", a[i + 1])
    return proc[2]


def _same(a, b):
    return bool(a and b) and os.path.realpath(a) == os.path.realpath(b)


# #437, #438: the order of the page's COLORS (static/js/util.js): a session with no color of its own gets the same one
# here as on the page, from its id, so its card and its terminal tab agree
FALLBACK = ("red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan")


def fallback_color(sid):
    h, raw = 0, str(sid or "").encode("utf-16-le")  # JS's charCodeAt: UTF-16 code units
    for k in range(0, len(raw), 2):
        h = (h * 31 + int.from_bytes(raw[k:k + 2], "little")) & 0xFFFFFFFF
    return FALLBACK[h % len(FALLBACK)]


def color_of(sid, colors):
    """A Codex session's color: the one the user gave it on the board, else the one from its id."""
    return colors.get(sid) or fallback_color(sid)


class Codex(Agent):
    name, label = "codex", "Codex"
    def helper(self):
        """AG-2, CX-13: its conversations go to Codex's own helper (recaps, close notes) while Codex is on; never to
        Claude's, and no hand-offs (a fork would write to the user's thread)."""
        return connections.codex_cli if self.on() else None

    def tail(self, path, chars):
        return tails.codex(path, chars)

    def __init__(self):
        self._cache: tuple = (0.0, [], [], False)  # (when, threads, terminals, live statuses)
        self._good: tuple = (0.0, [])  # AG-10 (#766): the last list Codex gave: (when, threads)
        self._blind = False  # AG-10: the last ask failed: who is missing from the list is not known to be gone
        self._files: dict = {}  # #851: a thread's id -> (when looked for, its rollout file or None)
        self._partial = False  # #851: the last list was cut at its budget: who is missing is not known to be gone either
        self._lock = threading.Lock()
        self._ready: tuple = (0.0, False)  # (when asked, setup_ready)
        self._ids: dict = {}  # a rollout file -> (its mtime, its thread's id or None): its first line read once

    def settings(self):
        return config.get().get("codex") or {}

    def on(self):
        """CX-1: off until the user turns it on; nothing to show without the codex command."""
        return bool(self.settings().get("on")) and bool(connections.codex.exe())

    def plugin_root(self):
        """CX-11: `codex plugin add mycenter@mycenter` puts the plugin in Codex's cache, one folder per version."""
        import glob
        roots = glob.glob(os.path.join(connections.codex.home(), "plugins", "cache", "*", "mycenter", "*", ".codex-plugin"))
        def ver(r):  # CX-18: the newest by its version, as the board's start picks it
            try:
                with open(os.path.join(r, "plugin.json"), encoding="utf-8") as f:
                    return tuple(int(x) for x in json.load(f)["version"].split("."))
            except Exception:
                return ()
        return os.path.dirname(max(roots, key=ver)) if roots else None

    def setup_missing(self):
        """CX-12: the plugin is installed and the user trusted its config guard (Codex runs a plugin's hooks only
        after the user reviews them: /hooks); else what is missing (#303). Asked of Codex once a minute."""
        now = time.time()
        if now - self._ready[0] < 60:
            return self._ready[1]
        why = "off" if not self.on() else "no_plugin" if not self.plugin_root() else "no_guard"
        if why == "no_guard":
            try:
                got = connections.codex.call("hooks/list", {"cwds": [config.DATA]})
                if any("hooks/guard.py" in (h.get("command") or "") and h.get("trustStatus") == "trusted" and h.get("enabled", True)
                       for d in got.get("data") or [] for h in d.get("hooks") or []):
                    why = None
            except Exception:
                pass
        self._ready = (now, why)
        return why

    def _look(self, now):
        with self._lock:
            when, threads, ttys, live = self._cache
            if now - when < LIST_TTL:
                return threads, ttys, live
            hours = float(self.settings().get("live_hours") or 8)
            ttys = codexlog.cli_ttys()
            # CX-6 (#505): a terminal's thread is on the board while the terminal runs, however long ago its last
            # turn: the list goes back to the oldest such terminal; live_sessions keeps an older thread only if it
            # got a terminal
            since = min([now - hours * 3600] + [x[3] for x in ttys if x[3]])
            try:
                threads = connections.codex.threads(since)
                live = connections.codex.live
                self._good, self._blind, self._partial = (now, threads), False, not connections.codex.complete
            except CodexError:
                # AG-10 (#766): no answer is no news: the last list stands in (marked stale), never an empty one that
                # would end every session's work; after KEEP with no answer the list is empty, but still not known
                threads = self._good[1] if now - self._good[0] < KEEP else []
                live, self._blind = False, True
            self._cache = (now, threads, ttys, live)
            return threads, ttys, live

    def live_sessions(self, index):
        if not self.on():
            return []
        now = time.time()
        threads, ttys, _live = self._look(now)
        blind = self.on() and self._blind  # AG-10: an old list stands in: its statuses are stale (a cut one's are not)
        recent = now - float(self.settings().get("live_hours") or 8) * 3600
        free = sorted(ttys, key=lambda t: -(t[3] or 0))  # the newest process first
        # CX-6a (#789): a terminal that names its thread (codex resume <id>) is that thread's, before any thread looks for
        # one by its folder: a newer thread of the same folder, its own terminal gone, never takes it
        # (#812) only `codex resume <id>` names its own thread; a terminal that resumes a thread not in the list (the
        # list is cut at its newest threads, or the thread is gone) is still that thread's: no other takes it by folder;
        # `codex fork <id>` runs a new thread: its parent never takes it
        named, parent_of = {}, {}
        for x in list(free):
            verb, tid = _verb(x[4])
            if verb == "resume" and tid:
                named.setdefault(tid, x)
                free.remove(x)
            elif verb == "fork" and tid:
                parent_of[x] = tid
        desktop_ids = {t.get("id") for t in threads if t.get("originator") == DESKTOP}
        named = {k: v for k, v in named.items() if k not in desktop_ids}
        listed = {t.get("id") for t in threads}
        threads = list(threads) + [t for t in (self._thread_file(k) for k in named if k not in listed) if t]  # #851
        out = []
        st = actions.load_state()
        left, colors = st.get("codex_left") or {}, st.get("codex_colors") or {}
        for t in threads:  # the newest thread first: it takes the newest terminal in its folder
            if (t.get("originator") or "").startswith(OWN + FOR_AGENT) or t.get("agentRole") or t.get("parentThreadId"):
                continue  # CX-3: the board's own threads; a subagent's thread (its parent's card holds it later)
            if t.get("id") in left and (t.get("updatedAt") or 0) <= left[t["id"]]:
                continue  # CX-21: taken off the board; a new turn brings it back
            sid = t.get("id")
            e = codexlog.LOG.update(sid, t.get("path"))
            st, flags = (t.get("status") or {}).get("type"), (t.get("status") or {}).get("activeFlags") or []
            if st == "active":
                status, waiting = ("waiting", "permission") if "waitingOnApproval" in flags else \
                    ("waiting", "input needed") if "waitingOnUserInput" in flags else ("busy", None)
            elif st == "systemError":
                status, waiting = "error", None
            else:  # CX-5: not held by the daemon (the desktop's own, or nobody's): its history says
                status, waiting = ("busy" if codexlog.LOG.in_turn(sid, now) else "idle"), None
            desktop = t.get("originator") == DESKTOP
            tty = None
            if not desktop:  # its own id on the command line (codex resume <id>), else the newest one in its folder
                tty = named.get(sid)
                if not tty:
                    tty = next((x for x in free if _same(_folder(x), t.get("cwd")) and parent_of.get(x) != sid), None)
                    if tty:
                        free.remove(tty)
            if not desktop and not tty and status == "idle":
                continue  # CX-6: a command line session whose terminal is gone has ended
            if not tty and (t.get("updatedAt") or 0) < recent:
                continue  # CX-6: older than codex.live_hours, only a terminal that still runs it keeps it (#505)
            orphan = not desktop and not tty and status == "waiting"  # CX-24: its terminal closed on a question
            if orphan:
                status, waiting = "idle", None  # nobody can answer it there: no question of the board's, Resume answers it
            ent = e.to_dict() if e else {"id": sid}
            ent["color"] = color_of(sid, colors)  # #438: the board keeps a Codex session's color; Codex has none
            if status == "idle":
                ent["pending_tool"] = None  # #290, CX-5: Codex's history keeps no approvals: a call left open is no question
            here = _folder(tty) if tty and named.get(sid) is tty else None  # #857: `codex resume <id> -C B` works in B
            cwd = here if here and (tty[2] or os.path.isabs(here)) else t.get("cwd") or ent.get("cwd")  # a relative -C needs the process's folder
            ent.update({"id": sid, "cwd": cwd, "title": t.get("name") or ent.get("title"),
                        "branch": (t.get("gitInfo") or {}).get("branch") or ent.get("branch"), "last_ts": _iso(t.get("updatedAt")) or ent.get("last_ts")})
            out.append({"agent": self.name, "pid": tty[0] if tty else None, "tty": tty[1] if tty else None, "bg": [],
                        "name": t.get("name") or (e and e.first_prompt) or None, "name_source": "codex", "status": status,
                        "status_since": t.get("updatedAt") or 0, "came": t.get("createdAt") or 0, "registry_cwd": cwd,
                        "entry": ent, "host": "app" if desktop else "term" if tty else "other", "app_id": None,
                        "waiting_for": waiting, "link": "codex://threads/" + urllib.parse.quote(sid) if desktop else None,
                        **({"orphan": True} if orphan else {}), **({"stale": True} if blind else {})})
        return out

    def capabilities(self, host):
        """CX-7, CX-21: what the board does for a Codex session: go to it, give it a text (Codex's queue), start and
        resume sessions, a fork in a terminal; rename it (Codex's own thread name, wherever it runs); close a command
        line session (/exit typed into its tab); take an app's thread off the board (the app keeps it); its color, kept
        by the board (#438: the card, and the board's terminal tab). No model or compact: Codex has no way to set them
        from outside."""
        if host == "term":
            return frozenset({"focus", "send", "new", "resume", "fork", "close", "rename", "color"})
        if host == "app":
            return frozenset({"focus", "send", "new", "resume", "leave", "rename", "color"})
        return frozenset({"resume", "rename", "leave", "color"})  # CX-24: no terminal: resume it, or take it off the board

    change_needs_tab = False  # CX-21: the name goes through Codex's app-server, not typed into a tab

    def change(self, sid, name=None, color=None, model=None, effort=None, compact=False):
        """CX-21: the thread's name in Codex's own store (thread/name/set): its app and `codex resume` show it too.
        #438: its color in the board's own state (Codex has none); the board paints its terminal tab with it."""
        if color:
            actions.update_state(lambda st: st.setdefault("codex_colors", {}).__setitem__(sid, color))
            self._stale()
        if not name:
            return []
        try:
            connections.codex.call("thread/name/set", {"threadId": sid, "name": name})
        except (CodexError, OSError) as x:
            raise i18n.UserError("codex_name", why=str(x)[:200])
        self._stale()  # the next look reads the new name
        return []

    def read_models(self):
        """AG-9 (#462): Codex's models from its app-server (model/list, read only), each with the reasoning efforts it
        supports and its default; the default model gives the efforts of a new session that names no model."""
        if not self.on():
            return None
        out, dflt, cursor = [], {"efforts": [], "effort": None}, None
        for _ in range(10):
            r = connections.codex.call("model/list", {"cursor": cursor} if cursor else {})
            for m in r.get("data") or []:
                value = m.get("model") or m.get("id")
                if not value:
                    continue
                efforts = [str(e.get("reasoningEffort") if isinstance(e, dict) else e) for e in m.get("supportedReasoningEfforts") or []]
                x = {"value": str(value), "name": str(m.get("displayName") or value), "main": not m.get("hidden"),
                     "efforts": efforts, "effort": m.get("defaultReasoningEffort")}
                out.append(x)
                if m.get("isDefault"):
                    dflt = {"efforts": efforts, "effort": x["effort"]}
            cursor = r.get("nextCursor")
            if not cursor:
                break
        return {"models": out, **dflt} if out else None

    def own_model(self):
        """#445: the model Codex itself starts with (`model` in its config.toml), read only; None when none is set."""
        try:
            with open(os.path.join(connections.codex.home(), "config.toml"), encoding="utf-8") as f:
                for line in f:
                    if line.lstrip().startswith("["):
                        return None  # only the top level: a profile's model is not Codex's own
                    m = re.match(r'\s*model\s*=\s*"([\w.:\[\]-]+)"\s*(#.*)?$', line)
                    if m:
                        return m.group(1)
        except OSError:
            pass
        return None

    PERMS = {"read-only": ["-s", "read-only"], "workspace-write": ["-s", "workspace-write"], "auto": ["--approve-for-me"]}
    EFFORTS = ("minimal", "low", "medium", "high", "xhigh")

    def new_flags(self, model=None, effort=None):
        """AG-1 (#438): a new Codex session's model, effort and sandbox from `codex.new_session`, as Claude's from
        `new_session`; empty: Codex's own. Never danger-full-access or the bypass: tasks carry text from mail and chats.
        Only a new session in a terminal: a resumed or forked one keeps its own, the app's threads the app's."""
        ns = self.settings().get("new_session") or {}
        model, effort, perm = model or ns.get("model"), effort or ns.get("effort"), ns.get("permissions")
        out = []
        if model and re.fullmatch(r"[\w.:\[\]-]+", str(model)):
            out += ["-m", str(model)]
        if effort in self.EFFORTS:
            out += ["-c", f'model_reasoning_effort="{effort}"']
        return out + self.PERMS.get(perm, [])

    def leave(self, sid):
        """CX-21: an app's thread leaves the board until its next turn; Codex keeps it."""
        now = time.time()
        actions.update_state(lambda st: st.setdefault("codex_left", {}).__setitem__(sid, now))
        self._stale()

    def blind(self):
        """AG-10 (#766): Codex did not answer the last ask for its threads; #851: or its answer was cut at the poll's
        budget. Either way a session missing from the list is not known to be gone (Close all, housekeeping wait)."""
        return self.on() and (self._blind or self._partial)

    def _thread_file(self, tid):
        """#851: a thread that is not in the list, as its own rollout file tells it: (a thread for live_sessions, or
        None). A terminal that runs `codex resume <id>` keeps its row however long the list is (CX-6)."""
        when, path = self._files.get(tid, (0.0, None))
        if not (path and os.path.exists(path)) and time.time() - when > 60:  # a file not found is looked for once a minute
            home = connections.codex.home()
            path = next((str(p) for sub in ("sessions", "archived_sessions")
                         for p in pathlib.Path(home, sub).glob("**/rollout-*-%s.jsonl" % glob_escape(tid))), None)
            self._files[tid] = (time.time(), path)
        e = path and codexlog.LOG.update(tid, path)
        return {"id": tid, "path": path, "cwd": e.cwd, "updatedAt": os.path.getmtime(path), "status": {}} if e else None

    def forget(self):
        self._stale()

    def _stale(self):
        with self._lock:
            self._cache = (0.0,) + tuple(self._cache[1:])

    def open_in(self):
        """CX-9, AG-6: where new and resumed Codex sessions open: `codex.open_in`, its desktop app by default, or a
        terminal of the board's (iterm, terminal, tmux), its own choice and not Claude's."""
        v = self.settings().get("open_in") or "app"
        return v if v in self.places else "app"

    def app_installed(self):
        return os.path.isdir("/Applications/ChatGPT.app") or os.path.isdir("/Applications/Codex.app")

    def closed_entries(self, rx):
        """AG-1, CX-23 (#333): its closed threads from Codex's own files (sessions and archived_sessions under
        CODEX_HOME), read only; the board's own threads and subagents' left out, as search leaves them (PANE-12)."""
        if not self.on():
            return {}
        out = {}
        home = connections.codex.home()
        colors = actions.load_state().get("codex_colors") or {}
        for folder in ("sessions", "archived_sessions"):
            for p in pathlib.Path(home, folder).rglob("rollout-*.jsonl"):
                if p.is_symlink():
                    continue
                path = str(p)
                try:
                    mtime = p.stat().st_mtime
                except OSError:
                    continue
                known = self._ids.get(path)
                if not known or known[0] != mtime:
                    try:
                        with open(path, encoding="utf-8") as f:
                            known = (mtime, history.thread_id(f))
                    except (OSError, ValueError):
                        known = (mtime, None)
                    self._ids[path] = known
                sid = known[1]
                if not sid:
                    continue
                e = codexlog.LOG.update(sid, path, rx)
                if e and e.n_prompts:
                    e.agent = self.name
                    e.color = color_of(sid, colors)  # #438: as on its live card
                    out[sid] = e
        return out

    def closed_capabilities(self):
        """What the board offers for a closed thread: open it again where Codex opens (CX-9), a fork in a terminal."""
        return frozenset({"resume", "rename"}) | (frozenset() if self.in_app() else frozenset({"fork"}))

    def launch(self, cwd, name=None, prompt=None, resume=None, fork=False, session_id=None, model=None, effort=None, color=None):
        """CX-9: in the app, a new thread in the folder with the prompt in its input box (the user sends it), or the
        thread opened (and the prompt queued for it); in a tab, `codex` there. The new thread's id is not known: None."""
        cwd = os.path.expanduser(cwd)
        if not os.path.isdir(cwd):
            raise i18n.UserError("no_dir", path=cwd)
        if resume and name and not fork:  # CX-21 (#822): a name given while it was closed goes to Codex's own store,
            try:                           # which its app, `codex resume` and the board read; not reached: kept locally
                self.change(resume, name=name)
            except i18n.UserError:
                pass
        ops.step("terminal")
        if self.in_app():
            if fork:
                raise i18n.UserError("agent_cannot", agent=self.label)
            if resume:
                actions.update_state(lambda st: (st.get("codex_left") or {}).pop(resume, None))  # CX-23: back on the board
                actions.open_url("codex://threads/" + urllib.parse.quote(resume))
                if prompt:
                    self.send(resume, [prompt])
                return resume
            q = {"path": cwd, **({"prompt": prompt} if prompt else {})}
            actions.open_url("codex://threads/new?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote))
            return None
        cmd = ["codex"] + (["fork", resume] if resume and fork else ["resume", resume] if resume else ["-C", cwd] + self.new_flags(model, effort))
        line = "cd " + shlex.quote(cwd) + " && " + " ".join(shlex.quote(c) for c in cmd)
        if prompt and not fork:  # SEC-5: the prompt from a private file, not on the command line the shell shows
            pf = actions.prompt_file("codex-" + uuid.uuid4().hex[:12], prompt)
            line += ' "$(cat ' + shlex.quote(pf) + ')"'
        actions.new_tab(line, self.open_in())  # AG-6: the terminal Codex's own setting names
        return resume if resume and not fork else None

    def send(self, sid, texts):
        """CX-8: each text through Codex's queue; the thread's holder runs it when the thread is free."""
        for text in texts:
            try:
                connections.codex.queue(sid, text)
            except subprocess.TimeoutExpired:  # ASG-22: Codex may have taken it and not answered in time
                raise base.Unsure("codex_unsure")
            except (CodexError, OSError) as x:
                raise i18n.UserError("codex_queue", why=str(x)[:200])

    def focus(self, session):
        if session.get("link"):
            actions.open_url(session["link"])
            return "ok"
        return super().focus(session)
