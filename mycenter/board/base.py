"""What every part of the board shares: the port, the sessions' index, a live session, colors, notes."""
from .. import agents
import os, re, time
from ..sessions import actions, core, fit
from ..settings import i18n


PORT = int(os.environ.get("MYCENTER_PORT", "7777"))


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


INDEX = core.Index()


def _short(path):
    return (path or "").replace(core.HOME + "/wrk/", "").replace(core.HOME, "~")


def linked_keys(st):
    """sid -> issue keys explicitly linked to it (picker, properties)."""
    return actions.task_links(st)


def used_colors():
    return [s["entry"].get("color") for s in agents.live_sessions(INDEX) if s["entry"].get("color")]


def task_color(key):
    """Color of the latest session of the task, so a task keeps its color across sessions."""
    sids = set(actions.load_state().get("tasks", {}).get(key, []))
    with INDEX.lock:
        es = [e for e in INDEX.entries.values() if (e.id in sids or (e.title and key in e.title)) and e.color]
    return max(es, key=lambda e: e.last_ts or "").color if es else None


def task_notes(key, but=None):
    """Handoff notes and Claude's away-summaries of earlier sessions that worked on the key (M-1: linked to it, named
    after it, on its branch, started with it, or wrote to it; not one that only mentions it), not of the session but."""
    st = actions.load_state()
    out, notes, linked = [], st.get("notes", {}), set(st.get("tasks", {}).get(key, []))
    with INDEX.lock:
        entries = sorted(INDEX.entries.values(), key=lambda e: e.last_ts or "")
    for e in entries:
        if e.id != but and (e.id in linked or fit.key_in(key, fit.named(None, e.title, e.branch, e.first_prompt, getattr(e, "wrote", None)))):
            for n in notes.get(e.id, []):
                out.append(f"[{(e.last_ts or '')[:10]} {e.title or e.ai_title or e.id[:8]}] {n['text']}")
            if e.away:  # without Claude Code's own hint at its end
                away = re.sub(r"\s*\(turn off recaps in /config\)\s*$", "", e.away)
                out.append(f"[{(e.last_ts or '')[:10]} {e.title or e.ai_title or e.id[:8]}] {away}")
    return list(dict.fromkeys(out))[-8:]  # the same away-summary can be recorded more than once


def known():
    """fit.known with every agent's live sessions (AG-1, #810): the sessions to look at, and the live ones by id."""
    from mycenter.sessions import fit
    return fit.known(INDEX, agents.live_sessions(INDEX))


def find_live(sid):
    for s in agents.live_sessions(INDEX):
        if s["entry"].get("id") == sid:
            return s
    return None


def can(s, *caps):
    """AG-3: a live session's agent allows one of these actions on its host."""
    host = s.get("host") or ("term" if s.get("tty") else "other")
    return bool(set(caps) & agents.of(s).capabilities(host))


def require(s, *caps):
    """AG-3, CX-7: an action the session's agent cannot do on its host says so: Claude's, that it has no tab the board
    can reach (as before the layer); another agent's, that it cannot from the board yet, in its name."""
    if not can(s, *caps):
        a = agents.of(s)
        raise i18n.UserError("no_terminal") if a is agents.claude else i18n.UserError("agent_cannot", agent=a.label)


def agent_of(sid):
    """AG-1: the agent of a session by its id, to act on it: a live one's own; a closed one's from its entry in the index
    (#333). An agent that is off says so (#444): its session is never given to another agent."""
    live = find_live(sid)
    e = None if live else INDEX.entries.get(sid)
    a = agents.of(live) if live else agents.of({"agent": getattr(e, "agent", None)})
    if not live and not a.on():  # a live session's agent is on: only an off one's sessions are not live
        raise i18n.UserError("agent_off", agent=a.label)
    return a


def add_note(sid, text):
    actions.update_state(lambda st: st.setdefault("notes", {}).setdefault(sid, []).append({"ts": time.time(), "text": text.strip()}))
