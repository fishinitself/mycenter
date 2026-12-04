"""GitHub issues's rule: which group an issue that involves me is in. The "GitHub" list (lists.github_preset) finds
the issues with a GitHub search through the gh CLI (the same connection as GitHub PRs) and gives each this verdict; an
older "issues" section is read as that list.

An issue waits for me when its latest comment is not mine and either mentions me (@login) or, on an issue assigned to
me, asks something (the ask patterns of Jira news, questions.ask_patterns()). The rest are grouped as assigned to me,
opened by me, or involving me otherwise.
"""
import re

from ..services import connections
from ..rules import turn

MENTION = re.compile(r"(?<![\w@.-])@[\w-]+")  # a mention of anyone on GitHub
DEFAULT_QUERY = "is:issue is:open involves:@me archived:false"
_me = {}


def _login():
    if "me" not in _me:
        _me["me"] = connections.github.login()
    return _me["me"]


def _plain(text):
    return re.sub(r"\s+", " ", re.sub(r"<!--.*?-->|```.*?```", " ", text or "", flags=re.S)).strip()


def classify(issue, me, ask, bots=None):
    """(group, why) of one issue from the search: "me" when its conversation waits for me (rules.md CONV-1..CONV-8,
    decided by turn.waits), else assigned, mine or involved."""
    author = (issue.get("author") or {}).get("login")
    assignees = [a["login"] for a in (issue.get("assignees") or {}).get("nodes") or []]
    said = []
    for c in (issue.get("comments") or {}).get("nodes") or []:
        a = c.get("author") or {}
        if not a:
            continue
        text = _plain(c.get("body") or "")
        to_me = turn.mentions(text, me)
        said.append({"who": a.get("login"), "text": text, "mine": a.get("login") == me, "bot": a.get("__typename") == "Bot",
                     "when": c.get("createdAt"), "to_me": to_me, "to_others": not to_me and bool(MENTION.search(text))})
    conv = {"messages": said, "closed": (issue.get("state") or "OPEN") != "OPEN",
            "concerns": me in assignees or author == me or any(m["mine"] for m in said)}
    w = turn.waits(conv, turn.Rules(ask=ask, bots=bots))
    last = said[-1] if said else None
    why = {"assigned_to_me": me in assignees, "opened_by_me": author == me, "last_comment_by": last["who"] if last else None}
    if last and not last["mine"]:
        why.update(mentions_me=last["to_me"], asks_pattern=next((r.pattern for r in ask if r.search(last["text"])), None))
    if w:
        return "me", why
    if me in assignees:
        return "assigned", why
    if author == me:
        return "mine", why
    return "involved", why