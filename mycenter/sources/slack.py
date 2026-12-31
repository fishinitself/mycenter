"""Slack: what waits for me in Slack, read with a user token of an app the user installs in their own workspace.

Connection "slack": {"token": "keychain:mycenter-slack", "days": 3, "interval": 90}, or a list of them for several
workspaces. The app needs these user token scopes, all read-only: search:read, im:read, im:history, mpim:read,
mpim:history, channels:history, groups:history, users:read.

Three kinds of messages, from the last "days":
- direct messages (one-to-one and group);
- messages that mention me (a search for <@my id>), with the replies after them;
- threads I wrote in.

Each is a conversation decided by the common rules (turn.waits, docs/rules.md CONV-1..CONV-6): it waits for me ("me")
when its last word is someone else's, is not an ack, not addressed to others, and mentions me or asks something (the
same ask patterns as Jira news); a conversation whose last word is someone else's but only tells something stays in its
kind's group; the rest are not shown. Slack
limits history reading for apps distributed outside its Marketplace; an app the user makes in their own workspace is
an internal app, which Slack does not limit that way.

A feed in the common item format (see feed.py).
"""
import re, threading, time, urllib.parse

from ..settings import config as cfgmod
from ..services import connections
from ..services.kinds.slack import SlackError
from ..rules import attention, turn
from . import feed, questions

GROUPS = ["me", "dm", "mention", "thread"]
DM_LIMIT = 50  # direct conversations read a poll
_lock = threading.Lock()
_state = {"items": [], "ts": 0, "errors": []}
_users = {}  # (team, user id) -> name




def workspaces():
    return [w for w in cfgmod.sources("slack") if w.get("token")]


def rules():
    ws = workspaces()
    return ws[0] if ws else None  # the feed's interval comes from the first workspace


def enabled():
    return bool(workspaces())


def _name(token, team, uid):
    if not uid:
        return ""
    k = (team, uid)
    if k not in _users:
        try:
            u = connections.slack.call(token, "users.info", user=uid)["user"]
            _users[k] = (u.get("profile") or {}).get("display_name") or u.get("real_name") or u.get("name") or uid
        except Exception:
            _users[k] = uid
    return _users[k]


def _plain(token, team, text):
    """Slack's markup as plain text: <@U1> as @name, <url|label> as label."""
    text = re.sub(r"<@(\w+)>", lambda m: "@" + _name(token, team, m[1]), text or "")
    text = re.sub(r"<#\w+\|([^>]+)>", r"#\1", text)
    text = re.sub(r"<(?:https?|mailto):[^|>]+\|([^>]+)>", r"\1", text)
    text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)
    return re.sub(r"\s+", " ", text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")).strip()


MENTION = re.compile(r"<@([A-Z0-9]+)(?:\|[^>]*)?>")


def _conv(token, team, uid, msgs):
    """Slack messages, oldest first, as a conversation for turn.waits."""
    said = []
    for m in msgs:
        ids = set(MENTION.findall(m.get("text") or ""))
        said.append({"who": _name(token, team, m.get("user")) if m.get("user") else m.get("username") or "bot",
                     "text": _plain(token, team, m.get("text")), "mine": m.get("user") == uid,
                     "bot": bool(m.get("bot_id")) or m.get("subtype") == "bot_message",
                     "to_me": uid in ids, "to_others": bool(ids - {uid}), "when": m.get("ts"), "raw": m})
    return {"messages": said}


def _group(conv, kind, ask):
    """'me' when the conversation waits for me, kind when its last word is someone else's news, else None."""
    if turn.waits(conv, turn.Rules(ask=ask)):
        return "me"
    return kind if turn.waits(conv, turn.Rules()) else None


def _link(base, channel, ts, thread=None):
    url = f"{base.rstrip('/')}/archives/{channel}/p{ts.replace('.', '')}"
    return url + (f"?thread_ts={thread}&cid={channel}" if thread and thread != ts else "")


def _poll_workspace(w, wi, ask, now):
    token = cfgmod.secret(w.get("token"))
    if not token:
        raise SlackError("no token")
    me = connections.slack.call(token, "auth.test")
    uid, team, base = me["user_id"], me.get("team_id"), me.get("url") or "https://slack.com"
    oldest = str(now - 86400 * float(w.get("days", 3)))
    found = {}  # id -> item

    def add(kind, channel, msgs, where, thread=None, extra=None):
        """msgs: the conversation, oldest first; the item shows its last word not mine."""
        conv = _conv(token, team, uid, msgs)
        group = _group(conv, kind, ask)
        if not group:
            return
        msg = next(m["raw"] for m in reversed(conv["messages"]) if not m["mine"])
        text = _plain(token, team, msg.get("text"))
        hit = next((r.pattern for r in ask if r.search(text)), None)
        who = _name(token, team, msg.get("user"))
        iid = f"{team}:{channel}:{thread or msg['ts']}"
        item = {"id": iid, "kind": "slack", "type": "chat", "ws": wi, "key": where, "where": where, "title": text[:160] or "(no text)",
                "url": _link(base, channel, msg["ts"], thread), "who": who,
                "when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(msg["ts"]))),
                "group": group, "urgent": group == "me", "sub": f"{who}: {text[:300]}", "sig": msg["ts"],
                "why": {"kind": kind, "asks_pattern": hit, **(extra or {})}}
        old = found.get(iid)
        if not old or old["sig"] < item["sig"]:
            found[iid] = item

    # direct messages whose latest message is not mine; at most DM_LIMIT conversations a poll
    cursor, read = None, 0
    while read < DM_LIMIT:
        r = connections.slack.call(token, "conversations.list", types="im,mpim", exclude_archived="true", limit=200, cursor=cursor)
        for c in r.get("channels") or []:
            if (c.get("is_im") and c.get("user") == uid) or read >= DM_LIMIT:
                continue  # notes to myself
            read += 1
            try:
                h = connections.slack.call(token, "conversations.history", channel=c["id"], oldest=oldest, limit=15).get("messages") or []
            except SlackError:
                continue  # a conversation the token cannot read: skip it, not the whole feed
            h = [m for m in h if m.get("type") == "message" and m.get("subtype") in (None, "bot_message")]
            if h:
                where = "@" + _name(token, team, c.get("user")) if c.get("is_im") else "group DM"
                add("dm", c["id"], h[::-1], where)
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break

    # mentions of me, with the replies after them in their thread
    after = time.strftime("%Y-%m-%d", time.gmtime(now - 86400 * (float(w.get("days", 3)) + 1)))
    for m in (connections.slack.call(token, "search.messages", query=f"<@{uid}> after:{after}", sort="timestamp", count=50)
              .get("messages") or {}).get("matches") or []:
        if m.get("user") == uid or float(m["ts"]) < float(oldest):
            continue
        ch = (m.get("channel") or {}).get("id")
        thread = _thread_of(m)
        later = _replies_after(token, ch, thread, m["ts"]) if thread else []
        name = (m.get("channel") or {}).get("name")
        add("mention", ch, [m] + later, "#" + name if name and not (m.get("channel") or {}).get("is_im") else "DM", thread=thread)

    # threads I wrote in
    seen = set()
    for m in (connections.slack.call(token, "search.messages", query=f"from:<@{uid}> after:{after}", sort="timestamp", count=50)
              .get("messages") or {}).get("matches") or []:
        ch, thread = (m.get("channel") or {}).get("id"), _thread_of(m) or m["ts"]
        if (ch, thread) in seen or len(seen) >= 20:
            continue
        seen.add((ch, thread))
        replies = _replies_after(token, ch, thread, "0")
        if not replies:
            continue
        if float(replies[-1]["ts"]) >= float(oldest):
            name = (m.get("channel") or {}).get("name")
            add("thread", ch, replies, ("#" + name) if name else "thread", thread=thread)
    return list(found.values())


def _thread_of(m):
    """The thread a search match belongs to: its thread_ts, which search gives only in the permalink."""
    q = urllib.parse.urlparse(m.get("permalink") or "").query
    return urllib.parse.parse_qs(q).get("thread_ts", [m.get("thread_ts")])[0]


def _replies_after(token, channel, thread, ts):
    try:
        r = connections.slack.call(token, "conversations.replies", channel=channel, ts=thread, oldest=ts, limit=50)
    except SlackError:
        return []
    return [x for x in r.get("messages") or [] if float(x["ts"]) > float(ts) and x.get("type") == "message"]


def poll():
    errors, items = [], []
    now = time.time()
    with _lock:
        prev = list(_state["items"])
    for wi, w in enumerate(workspaces()):
        try:
            ask = [re.compile(a, re.I) for a in questions.ask_patterns(w.get("ask_patterns"))]  # CONV-8
            items += _poll_workspace(w, wi, ask, now)
        except Exception as e:
            errors.append("Slack: " + cfgmod.err_text(e))
            items += [i for i in prev if i.get("ws") == wi]  # what this workspace had stays
    seen = set()
    items = [i for i in items if not (i["id"] in seen or seen.add(i["id"]))]
    items.sort(key=lambda i: i["when"] or "", reverse=True)
    items.sort(key=lambda i: GROUPS.index(i["group"]))
    with _lock:
        _state.update(items=items, ts=time.time(), errors=errors)


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "groups": GROUPS, "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled()}


def explain(query, limit=10):
    """Why the Slack messages matching query (a part of the text, the sender or the channel) are in their group."""
    q = (query or "").strip().lower()
    out = []
    for it in snapshot()["items"]:
        if q and q not in it["title"].lower() and q not in it["who"].lower() and q not in it["key"].lower() and q != it["id"].lower():
            continue
        out.append({k: it.get(k) for k in ("id", "key", "title", "who", "when", "group", "why", "url")} | {
            "group_rule": "me: the last word is someone else's, not an ack, not to others, and mentions me or asks "
                          "something (turn.waits, questions.ask_patterns); else dm, mention or thread: the last word is "
                          "someone else's news"})
        if len(out) >= limit:
            break
    by_url = {it.get("url"): it for it in snapshot()["items"]}
    return [d | {"attention": attention.explain(FEED.name, by_url.get(d.get("url"), {}))} for d in out]


def refresh_soon():
    FEED.refresh_soon()


FEED = feed.register(feed.Feed("slack", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: rules(), interval=90, minimum=60, generic=True))
