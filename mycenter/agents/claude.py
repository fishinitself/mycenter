"""AG-1 (#261): Claude Code as the board's agent. Its sessions come from Claude Code's session registry and transcripts
(sessions/core), start and resume through `claude` in a terminal tab or the Claude app (sessions/actions), and the
Claude app's own store (sessions/appstore). Everything here calls those modules at call time, so the board behaves
exactly as before the layer."""
import urllib.parse

from ..services import connections
from ..sessions import actions, appstore, core, tails
from ..settings import config
from .base import Agent

_TERM = frozenset({"focus", "new", "resume", "fork", "send", "close", "rename", "color", "compact", "model", "handover"})
_APP = frozenset({"focus", "new", "resume", "send_later", "leave", "handover"})  # S-20: nothing can be typed into an app session
_OTHER = frozenset({"resume", "fork", "handover"})  # an IDE's session: no tab the board can reach


class Claude(Agent):
    name, label = "claude", "Claude"

    def on(self):
        """AG-1 (#444): on unless the user turned it off (`claude.on`), and always while no other agent is on: the last
        agent on cannot be turned off."""
        from . import AGENTS
        if (config.get().get("claude") or {}).get("on") is not False:
            return True
        return not any(a.on() for a in AGENTS.values() if a is not self)

    def helper(self):
        return connections.claude if self.on() else None  # CX-13: Claude's conversations to Claude's helper only

    def tail(self, path, chars):
        return tails.claude(path, chars)

    def read_models(self):
        """AG-9 (#462): Claude Code's /model list: its main models first (not "overflow"), each with the efforts it
        supports; "default" (Claude Code's own choice) gives the efforts of a new session that names no model."""
        raw = connections.claude.models() if self.on() else None
        if not raw:
            return None
        out, dflt = [], {}
        for m in raw:
            if not isinstance(m, dict) or not m.get("value"):
                continue
            efforts = [str(e) for e in (m.get("supportedEffortLevels") or [])] if m.get("supportsEffort") else []
            if m["value"] == "default":
                dflt = {"efforts": efforts, "effort": None}
                continue
            out.append({"value": str(m["value"]), "name": str(m.get("displayName") or m["value"]), "main": not m.get("overflow"),
                        "efforts": efforts, "effort": None})
        return {"models": out, **(dflt or {"efforts": [], "effort": None})} if out else None

    def transcript(self, session, index):
        return index.find_path((session.get("entry") or {}).get("id"))

    def setup_missing(self):
        return None  # the board's own setup agent: its plugin or the clone's skills, its guard hook

    def live_sessions(self, index):
        if not self.on():  # #444: off, its sessions are not on the board
            return []
        out = core.live_sessions(index)
        for s in out:  # AG-1: how the page opens it in its app
            if s.get("app_id"):
                s["link"] = "claude://code/continue?session=" + urllib.parse.quote(s["app_id"])
        return out

    def capabilities(self, host):
        return _TERM if host == "term" else _APP if host == "app" else _OTHER

    def launch(self, cwd, name=None, prompt=None, resume=None, fork=False, session_id=None, model=None, effort=None, color=None):
        return actions.launch(cwd, name=name, prompt=prompt, resume=resume, fork=fork, session_id=session_id, model=model,
                              effort=effort, color=color)

    def send(self, sid, texts):
        actions.queue_commands(sid, texts)

    def queue_in(self, st, sid, texts, asg=None):  # ASG-15: its queue is the board's: typed into its tab, taken by its Stop hook
        actions.enqueue(st, sid, texts, asg)
        return True

    def change(self, sid, name=None, color=None, model=None, effort=None, compact=False):
        """Claude Code's own commands, typed into the session when it is idle."""
        cmds = (["/rename " + name] if name else []) + [f"/{k} {v}" for k, v in (("color", color), ("model", model), ("effort", effort)) if v] \
            + (["/compact"] if compact else [])
        if cmds:
            self.send(sid, cmds)
        return cmds

    def in_app(self):
        return actions.in_app()

    def open_in(self):
        """AG-6: `open_in`, iTerm2 when it names none."""
        v = actions.config().get("open_in") or "iterm"
        return v if v in self.places else "iterm"

    def app_installed(self):
        import os
        return os.path.isdir("/Applications/Claude.app") or bool(
            os.environ.get("LOCALAPPDATA") and os.path.isdir(os.path.join(os.environ["LOCALAPPDATA"], "AnthropicClaude")))

    def wait_open(self, sid, since, timeout=20):
        return appstore.wait_open(sid, since, timeout=timeout)

    def leave(self, sid):
        appstore.forget(sid)
