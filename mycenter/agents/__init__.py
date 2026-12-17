"""AG-1 (#261): the agents the board works with. Each agent is a provider with the same operations (base.Agent); the
board reaches an agent's sessions only through this layer (AG-4), so a second agent (Codex, #247) is one more provider,
not changes all over the board. Claude is the only provider for now."""
from .base import Agent, CAPABILITIES
from .claude import Claude
from .codex import Codex

claude, codex = Claude(), Codex()
AGENTS: dict[str, Agent] = {a.name: a for a in (claude, codex)}

__all__ = ["Agent", "CAPABILITIES", "AGENTS", "claude", "codex", "default", "setup", "get", "of", "live_sessions"]


def default():
    """CX-10: the agent new work goes to: the `agent` setting, Codex only while it is on; else Claude."""
    from ..settings import config
    want = AGENTS.get(config.get().get("agent") or "claude")
    return want if want is not None and (want is claude or getattr(want, "on", lambda: True)()) else claude


def setup():
    """CX-12: the agent of the board's setup sessions: the agent for new work when it is set up for them; else Claude."""
    a = default()
    return a if a is claude or a.setup_ready() else claude


def get(name):
    return AGENTS.get(name or "")


def of(session):
    """The agent of a session the board shows (a dict with "agent"); without one (a closed session from Claude's
    transcript index, for now the only archive), the default."""
    name = session.get("agent") if isinstance(session, dict) else None
    return AGENTS.get(name or "") or default()


def live_sessions(index):
    """AG-1: every agent's live sessions, each saying whose it is ("agent")."""
    out = []
    for a in AGENTS.values():
        for s in a.live_sessions(index):
            s.setdefault("agent", a.name)
            out.append(s)
    return out
