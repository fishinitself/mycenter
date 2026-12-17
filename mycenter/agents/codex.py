"""CX-1..CX-7 (#263): Codex as the board's second agent, read only for now: its live sessions with their status, and
going to them. Its threads come from Codex's app-server (services.connections.codex): through the daemon of its
command line when that runs (live statuses), else through a child of the board's own; what each says from its rollout
file (sessions.codexlog). Sending, new and resumed sessions come next (#247, step 3b)."""
import os, shlex, threading, time
import urllib.parse

from ..services import connections
from ..settings import config, i18n
from ..sessions import actions, codexlog
from .base import Agent

LIST_TTL = 5          # the thread list and the terminals, asked at most this often
DESKTOP = "Codex Desktop"
OWN = ("mycenter",)   # CX-3: the board's own clients (connections.CodexServer.NAME, the spikes)


def _args(cmd):
    try:
        return shlex.split(cmd or "")
    except ValueError:
        return (cmd or "").split()


def _folder(proc):
    """CX-6: where a command line session works: its -C/--cd, else the process's folder."""
    a = _args(proc[4])
    for i, x in enumerate(a[:-1]):
        if x in ("-C", "--cd"):
            return os.path.join(proc[2] or "", a[i + 1])
    return proc[2]


def _same(a, b):
    return bool(a and b) and os.path.realpath(a) == os.path.realpath(b)


class Codex(Agent):
    name, label = "codex", "Codex"
    helper_reads = False  # AG-2: its conversations never go to the helper model (recaps, close notes, hand-offs)

    def __init__(self):
        self._cache: tuple = (0.0, [], [], False)  # (when, threads, terminals, live statuses)
        self._lock = threading.Lock()

    def settings(self):
        return config.get().get("codex") or {}

    def on(self):
        """CX-1: off until the user turns it on; nothing to show without the codex command."""
        return bool(self.settings().get("on")) and bool(connections.codex.exe())

    def _look(self, now):
        with self._lock:
            when, threads, ttys, live = self._cache
            if now - when < LIST_TTL:
                return threads, ttys, live
            hours = float(self.settings().get("live_hours") or 8)
            try:
                threads = connections.codex.threads(now - hours * 3600)
                live = connections.codex.live
            except connections.CodexError:
                threads, live = [], False
            ttys = codexlog.cli_ttys() if threads else []
            self._cache = (now, threads, ttys, live)
            return threads, ttys, live

    def live_sessions(self, index):
        if not self.on():
            return []
        now = time.time()
        threads, ttys, _live = self._look(now)
        free = sorted(ttys, key=lambda t: -(t[3] or 0))  # the newest process first
        out = []
        for t in threads:  # the newest thread first: it takes the newest terminal in its folder
            if (t.get("originator") or "").startswith(OWN) or t.get("agentRole") or t.get("parentThreadId"):
                continue  # CX-3: the board's own threads; a subagent's thread (its parent's card holds it later)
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
                tty = next((x for x in free if sid in _args(x[4])), None) or \
                    next((x for x in free if _same(_folder(x), t.get("cwd"))), None)
                if tty:
                    free.remove(tty)
            if not desktop and not tty and status == "idle":
                continue  # CX-6: a command line session whose terminal is gone has ended
            ent = e.to_dict() if e else {"id": sid}
            ent.update({"id": sid, "cwd": t.get("cwd") or ent.get("cwd"), "title": t.get("name") or ent.get("title"),
                        "branch": (t.get("gitInfo") or {}).get("branch") or ent.get("branch"), "last_ts": t.get("updatedAt") or ent.get("last_ts")})
            out.append({"agent": self.name, "pid": tty[0] if tty else None, "tty": tty[1] if tty else None, "bg": [],
                        "name": t.get("name") or (e and e.first_prompt) or None, "name_source": "codex", "status": status,
                        "status_since": t.get("updatedAt") or 0, "came": t.get("createdAt") or 0, "registry_cwd": t.get("cwd"),
                        "entry": ent, "host": "app" if desktop else "term" if tty else "other", "app_id": None,
                        "waiting_for": waiting, "link": "codex://threads/" + urllib.parse.quote(sid) if desktop else None})
        return out

    def capabilities(self, host):
        return frozenset({"focus"}) if host in ("app", "term") else frozenset()  # CX-7: read only until step 3b

    def launch(self, cwd, name=None, prompt=None, resume=None, fork=False, session_id=None, model=None, effort=None, color=None):
        raise i18n.UserError("agent_cannot", agent=self.label)

    def send(self, sid, texts):
        raise i18n.UserError("agent_cannot", agent=self.label)

    def focus(self, session):
        if session.get("link"):
            actions.open_url(session["link"])
            return "ok"
        return super().focus(session)
