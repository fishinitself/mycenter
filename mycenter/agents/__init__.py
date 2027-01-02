"""AG-1 (#261): the agents the board works with. Each agent is a provider with the same operations (base.Agent); the
board reaches an agent's sessions only through this layer (AG-4), so a second agent (Codex, #247) is one more provider,
not changes all over the board. Claude is the only provider for now."""
from .base import Agent, CAPABILITIES
from .claude import Claude
from .codex import Codex
from ..sessions import core

claude, codex = Claude(), Codex()
AGENTS: dict[str, Agent] = {a.name: a for a in (claude, codex)}
# AG-1 (#333): the index holds every agent's closed sessions, each read by its own provider
core.CLOSED_SOURCES.append(lambda rx: {k: v for a in list(AGENTS.values()) for k, v in a.closed_entries(rx).items()})
core.CLAUDE_ON[0] = lambda: claude.on()  # #444: Claude's transcripts are read only while Claude is on

__all__ = ["Agent", "CAPABILITIES", "AGENTS", "claude", "codex", "default", "on_agents", "setup", "setup_why", "shared_helper", "get", "of", "live_sessions"]


def default():
    """CX-10, #444: the agent new work goes to: the `agent` setting while that agent is on; else the first one on."""
    from ..settings import config
    want = AGENTS.get(config.get().get("agent") or "claude")
    return want if want is not None and want.on() else on_agents()[0]


def on_agents():
    """#444: the agents on, Claude first; never none (the last one on stays on)."""
    return [a for a in AGENTS.values() if a.on()] or [claude]


def setup():
    """CX-12: the agent of the board's setup sessions: the agent for new work when it is set up for them; else Claude."""
    a = default()  # #444: even with Claude off: the guard that keeps the config's passwords from the session comes first
    return a if a is claude or a.setup_ready() else claude


def shared_helper():
    """CX-13: the helper of the jobs that read no session (the Radar's check, a list's queries): the `helper` setting,
    Codex only while it is on; else Claude. A source's text goes to it only as the source's rule allows (SRC-12)."""
    from ..services import connections
    return connections.shared_helper()


def setup_why():
    """CX-12 (#303): why the board's setup sessions are not the agent for new work's: {"agent", "code"}; None when
    they are."""
    want = AGENTS.get(_wanted()) or claude
    s = setup()
    return None if s is want else {"agent": want.name, "code": want.setup_missing() or "off"}


def _wanted():
    from ..settings import config
    return config.get().get("agent") or "claude"


def get(name):
    return AGENTS.get(name or "")


def of(session):
    """The agent of a session the board shows (a dict with "agent"); without one, Claude: the closed sessions of
    Claude's transcript index carry no name (AG-1, #427). Never the agent for new work: a session keeps its own agent,
    whatever that setting says now."""
    name = session.get("agent") if isinstance(session, dict) else None
    return AGENTS.get(name or "") or claude


def blind():
    """AG-10 (#766): the agents whose live list is not known now."""
    return frozenset(a.name for a in AGENTS.values() if a.blind())


def forget():
    """#857: every agent's next look asks its source again (before a removal: who works where, now)."""
    for a in AGENTS.values():
        a.forget()


def live_sessions(index):
    """AG-1: every agent's live sessions, each saying whose it is ("agent")."""
    out = []
    for a in AGENTS.values():
        for s in a.live_sessions(index):
            s.setdefault("agent", a.name)
            out.append(s)
    return out
