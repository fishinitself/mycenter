"""SRC-12 (#280): where a source's text may go. One rule per source (`text_to.<src>`): the agents that may get its
text, and for Claude the organization its signed-in account must belong to. Every way a source's text leaves the
board for a model or a session asks here: the Radar's check, Ask and the sessions made for an item, the tools a
session calls, and the model's calls about a session that took such text (its recaps, its close note, a hand-off).
No rule: no limit, for every source alike, Teams too. A rule that names a Claude organization keeps a source that
asks for it (Teams, TEAMS-7) off as a whole while another account is signed in: `source_off`."""
from ..settings.textrules import DEFAULTS, NAMES, _acct, claude_account, rule, source_off, src_of  # noqa: F401  here too, as before


def why_not(agent, about):
    """Why `about`'s text may not go to `agent` (a name; None: not known): (code, args) for i18n; None when it may."""
    src = src_of(about)
    r = rule(src) if src else None
    if not r:
        return None
    name = NAMES.get(src, src)
    allowed = [a for a in r.get("agents") or [] if a]
    if allowed and agent not in allowed:
        return "tg_agent", {"src": name, "agents": ", ".join(a.capitalize() for a in allowed)}
    if not agent:
        return "tg_agent", {"src": name, "agents": ", ".join(a.capitalize() for a in allowed) or "?"}
    if agent == "claude" and "claude_org" in r:
        if not r["claude_org"]:
            return "tg_noorg", {"src": name}
        acc = claude_account()
        if not acc:
            return "tg_account", {"src": name}
        if acc["org"] != r["claude_org"]:
            return "tg_org", {"src": name}
    return None


def allows(agent, about):
    return why_not(agent, about) is None


def pick(default, about, agents):
    """The agent for a new session with `about`'s text: the agent for new work when it may get it, else the first that
    may (in `agents`' order); None when none may."""
    if allows(default.name, about):
        return default
    return next((a for a in agents if allows(a.name, about)), None)


def mark(sid, about):
    """A session took a limited source's text: its model calls (recaps, the close note, a hand-off) ask here too."""
    src = src_of(about)
    if not sid or not src or not rule(src):
        return
    from ..sessions import actions

    def put(st):
        got = st.setdefault("text_from", {}).setdefault(sid, [])
        if src not in got:
            got.append(src)
    actions.update_state(put)


def session_ok(agent, sid):
    """The model's calls about a session (its agent's helper) may read it: each limited source it took allows them."""
    from ..sessions import actions
    srcs = ((actions.load_state().get("text_from") or {}).get(sid) or []) if sid else []
    return all(allows(agent, s) for s in srcs)
