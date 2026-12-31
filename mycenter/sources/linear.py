"""Linear: its inbox (notifications) and my open issues, read with a personal API key (GraphQL, api.linear.app).

Connection "linear": {"api_key": "keychain:mycenter-linear", "name": ..., "days": 7, "interval": 120}, or a list of
them for several workspaces. The key is made in Linear: Settings → Security & access → Personal API keys; read access
is enough.

- Waits for me: an unread notification that assigns an issue to me or mentions me in it, or a comment notification
  whose issue's conversation waits for me by the common rules (turn.waits, docs/rules.md CONV-1..CONV-7; the same
  ask patterns as Jira news).
- Inbox: the other unread notifications about issues.
- Assigned: my open issues that have no unread notification.
A notification read or archived in Linear leaves the board.

A feed in the common item format (see feed.py).
"""
import re, threading, time

from ..settings import config as cfgmod
from ..services import connections
from ..services.kinds.linear import LinearError
from ..rules import attention, turn
from . import feed, questions

GROUPS = ["me", "inbox", "assigned"]
FOR_ME = {"issueMention", "issueAssignedToYou", "issueReactionMention"}  # about me as such; comments ask turn.waits
MENTION = re.compile(r"(?<![\w@.-])@([\w.-]+)")
DONE = {"completed", "canceled"}
QUERY = """query($since: DateTimeOrDuration!) {
  viewer { id name displayName }
  notifications(first: 100, filter: {createdAt: {gt: $since}}) { nodes {
    id type createdAt readAt archivedAt snoozedUntilAt actor { name }
    ... on IssueNotification { issue { id identifier title url state { type } assignee { id } creator { id }
      comments(last: 20) { nodes { body createdAt user { id name } botActor { name } } } }
      comment { body url user { name } } } } }
  issues: viewer { assignedIssues(first: 50, filter: {state: {type: {nin: ["completed", "canceled"]}}}, orderBy: updatedAt) {
    nodes { id identifier title url updatedAt state { name } } } } }"""

_lock = threading.Lock()
_state = {"items": [], "ts": 0, "errors": []}




def workspaces():
    return [w for w in cfgmod.sources("linear") if w.get("api_key")]


def rules():
    ws = workspaces()
    return ws[0] if ws else None


def enabled():
    return bool(workspaces())


def _plain(text):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text or "")       # images
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)          # links: their label
    return re.sub(r"\s+", " ", re.sub(r"[*_`>#]+", "", text)).strip()


def _conv(issue, me):
    """The issue's comments, oldest first, as a conversation for turn.waits."""
    said, handle = [], me.get("displayName")
    for c in sorted(((issue.get("comments") or {}).get("nodes") or []), key=lambda c: c.get("createdAt") or ""):
        u, text = c.get("user") or {}, _plain(c.get("body"))
        names = {x.lower() for x in MENTION.findall(text)}
        said.append({"who": u.get("name") or (c.get("botActor") or {}).get("name") or "bot", "text": text,
                     "mine": bool(u) and u.get("id") == me.get("id"), "bot": not u or bool(c.get("botActor")),
                     "to_me": turn.mentions(text, handle), "to_others": bool(names - {(handle or "").lower()}),
                     "when": c.get("createdAt")})
    ids = {(issue.get(k) or {}).get("id") for k in ("assignee", "creator")}
    return {"messages": said, "closed": (issue.get("state") or {}).get("type") in DONE,
            "concerns": me.get("id") in ids or any(m["mine"] for m in said)}


def _group(n, me, ask):
    """'me' when the notification is about me as such or its issue's conversation waits for me, else 'inbox'."""
    if n["type"] in FOR_ME:
        return "me"
    if n.get("comment") and turn.waits(_conv(n["issue"], me), turn.Rules(ask=ask)):
        return "me"
    return "inbox"


def _poll_workspace(w, wi, ask, now):
    key = cfgmod.secret(w.get("api_key"))
    if not key:
        raise LinearError("no API key")
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 86400 * float(w.get("days", 7))))
    d = connections.linear.call(key, QUERY, {"since": since})
    items, have = {}, set()
    for n in d["notifications"]["nodes"]:
        issue = n.get("issue")
        if not issue or n.get("readAt") or n.get("archivedAt"):
            continue
        if n.get("snoozedUntilAt") and n["snoozedUntilAt"] > time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)):
            continue
        c = n.get("comment") or {}
        text = _plain(c.get("body"))
        hit = next((r.pattern for r in ask if r.search(text)), None) if text else None
        urgent = _group(n, d["viewer"], ask) == "me"
        who = (n.get("actor") or {}).get("name") or (c.get("user") or {}).get("name") or ""
        iid = f"{wi}:{issue['id']}"
        item = {"id": iid, "kind": "linear", "type": "issue", "ws": wi, "key": issue["identifier"], "where": issue["identifier"].split("-")[0], "title": issue.get("title") or "",
                "url": c.get("url") or issue.get("url"), "who": who, "when": n["createdAt"],
                "group": "me" if urgent else "inbox", "urgent": urgent,
                "sub": (f"{who}: {text[:300]}" if text else f"{who}: {n['type']}"), "sig": n["createdAt"],
                "why": {"notification": n["type"], "asks_pattern": hit, "unread": True}}
        old = items.get(iid)
        if not old or (item["urgent"], item["when"]) > (old["urgent"], old["when"]):  # the issue's most pressing news
            items[iid] = item
        have.add(issue["id"])
    for i in d["issues"]["assignedIssues"]["nodes"]:
        if i["id"] in have:
            continue
        items[f"{wi}:{i['id']}"] = {"id": f"{wi}:{i['id']}", "kind": "linear", "type": "issue", "ws": wi, "key": i["identifier"], "where": i["identifier"].split("-")[0], "title": i.get("title") or "",
                                    "url": i.get("url"), "who": "", "when": i.get("updatedAt"), "group": "assigned", "urgent": False,
                                    "sub": (i.get("state") or {}).get("name") or "", "sig": i.get("updatedAt") or "",
                                    "why": {"assigned_to_me": True, "unread_notification": False}}
    return list(items.values())


def poll():
    errors, items, now = [], [], time.time()
    with _lock:
        prev = list(_state["items"])
    for wi, w in enumerate(workspaces()):
        try:
            ask = [re.compile(a, re.I) for a in questions.ask_patterns(w.get("ask_patterns"))]  # CONV-8
            items += _poll_workspace(w, wi, ask, now)
        except Exception as e:
            errors.append("Linear: " + cfgmod.err_text(e))
            items += [i for i in prev if i.get("ws") == wi]  # what this workspace had stays
    items.sort(key=lambda i: i["when"] or "", reverse=True)
    items.sort(key=lambda i: GROUPS.index(i["group"]))
    with _lock:
        _state.update(items=items, ts=time.time(), errors=errors)


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "groups": GROUPS, "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled()}


def explain(query, limit=10):
    """Why the Linear issues matching query (an identifier such as ABC-12, or a part of the title) are in their group."""
    q = (query or "").strip().lower()
    out = []
    for it in snapshot()["items"]:
        if q and q != it["key"].lower() and q not in it["title"].lower():
            continue
        out.append({k: it.get(k) for k in ("key", "title", "url", "who", "when", "group", "sub", "why")} | {
            "group_rule": "me: an unread notification that mentions me, assigns the issue to me, or brings a comment that asks "
                          "something (questions.ask_patterns), by turn.waits on the issue's comments; inbox: other unread notifications; assigned: my open issues "
                          "without an unread notification. Read or archived notifications leave the board."})
        if len(out) >= limit:
            break
    by_url = {it.get("url"): it for it in snapshot()["items"]}
    return [d | {"attention": attention.explain(FEED.name, by_url.get(d.get("url"), {}))} for d in out]


def refresh_soon():
    FEED.refresh_soon()


FEED = feed.register(feed.Feed("linear", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: rules(), interval=120, minimum=60, generic=True))
