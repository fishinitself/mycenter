"""SRC-12, TEAMS-7 (#280, #409): the rules of where a source's text may go, and the Claude Code account they are checked
against. Here, under every layer, so that a connection (Teams, services) can keep itself off as well as the agents'
text gate (agents/textgate) can keep the text in."""
import json, os

from . import config

DEFAULTS: dict = {}  # #280: no source has a rule of its own; the user sets them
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


def source_off(src):
    """TEAMS-7 (#409): a source whose rule names a Claude organization (`claude_org`) works at all, its sign-in and its
    every call, only while Claude Code is signed in to that organization: (code, args) why it is off now; None when it
    may work. No rule, or one without `claude_org`: no limit (SRC-12)."""
    r = rule(src)
    if not r or "claude_org" not in r:
        return None
    name = NAMES.get(src, src)
    if not r["claude_org"]:
        return "so_noorg", {"src": name}
    acc = claude_account()
    if not acc:
        return "so_account", {"src": name}
    if acc["org"] != r["claude_org"]:
        return "so_org", {"src": name}
    return None


_GONE = object()


def loosened(old, new):
    """#411: the sources whose rule `new` (a whole `text_to`) makes looser than `old`: the rule gone or emptied, an agent
    allowed that was not (an empty list allows every agent), its Claude organization dropped or changed. Adding a rule,
    or narrowing one, is not loosening."""
    old, new = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
    out = []
    for src, o in old.items():
        if not o:
            continue
        n = new.get(src) or {}
        oa, na = set(o.get("agents") or []), set(n.get("agents") or [])
        if ((oa and (not na or not na <= oa))  # a rule gone allows every agent, or drops its organization
                or ("claude_org" in o and n.get("claude_org", _GONE) != o["claude_org"])):
            out.append(src)
    return sorted(out)
