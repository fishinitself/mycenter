"""SRC-12 (#280): where a source's text may go. One rule per source (`text_to.<src>`): the agents that may get its
text, and for Claude the organization its signed-in account must belong to. Every way a source's text leaves the
board for a model or a session asks here: the Radar's check, Ask and the sessions made for an item, the tools a
session calls, and the model's calls about a session that took such text (its recaps, its close note, a hand-off).
No rule: no limit. Teams has one unless the user changes it (TEAMS-7): only Claude, only the organization's account."""
import json, os

from ..settings import config

DEFAULTS = {"teams": {"agents": ["claude"], "claude_org": ""}}  # "": an organization is needed, none is set yet
NAMES = {"teams": "Teams", "mail": "Mail", "jira": "Jira", "github": "GitHub", "gitlab": "GitLab", "gitea": "Gitea",
         "bitbucket": "Bitbucket", "slack": "Slack", "linear": "Linear"}
_acct = {"key": None, "val": None}


def src_of(about):
    """The source an item's text came from: its "src" (a Teams item's kind says so too); a string is a source."""
    if isinstance(about, str):
        return about or None
    if not isinstance(about, dict):
        return None
    if str(about.get("kind") or "").lower().startswith("teams"):
        return "teams"
    return about.get("src") or None


def rule(src):
    """The rule of a source: the user's (`text_to.<src>`, {} = no limit), else the default; None: no limit."""
    rules = config.get().get("text_to") or {}
    r = rules[src] if isinstance(rules, dict) and src in rules else DEFAULTS.get(src)
    return r or None


def claude_account():
    """The organization of the Claude Code account signed in, {"org", "org_name"}, read fresh (by the file's change)
    from Claude Code's own config; None when there is none that can be read: an API key, no sign-in, no file."""
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return None
    d = os.environ.get("CLAUDE_CONFIG_DIR")
    path = os.path.join(d, ".claude.json") if d else os.path.expanduser("~/.claude.json")
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (path, st.st_mtime, st.st_size)
    if _acct["key"] != key:
        try:
            with open(path, encoding="utf-8") as f:
                acc = json.load(f).get("oauthAccount") or {}
        except (OSError, ValueError, AttributeError):
            acc = {}
        org = acc.get("organizationUuid") if isinstance(acc, dict) else None
        _acct.update(key=key, val={"org": org, "org_name": acc.get("organizationName") or ""} if org else None)
    return _acct["val"]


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
