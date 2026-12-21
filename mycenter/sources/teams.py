"""Microsoft Teams: what waits for me in my chats (TEAMS-8..10), read through Microsoft Graph as me (TEAMS-1), only
while Teams may work at all (TEAMS-7: Teams.access() refuses otherwise, and then the feed holds nothing).

Chats: one-to-one, group and meeting chats with a message in the last "days" (`teams[].days`, 3). The list comes
newest first with its last message (`/me/chats?$expand=lastMessagePreview`), so a chat whose last word is mine, or is
older than the window, is not read further; at most CHAT_LIMIT chats are read a poll, each its last MESSAGES messages.

Each chat is a conversation decided by the common rules (turn.waits, CONV-1..CONV-3, CONV-5, CONV-6, CONV-8): it waits
for me ("me") when its last word is someone else's, not an ack, not a bot's, not addressed to others, and mentions me
or asks something; a chat whose last word is someone else's news is in "chat"; the rest are not shown. Channels come in
a later step (#253).

A feed in the common item format (see feed.py).
"""
import calendar, html, re, threading, time, urllib.parse

from ..settings import config as cfgmod
from ..services import connections
from ..rules import turn
from . import feed, questions

GROUPS = ["me", "chat"]
CHAT_LIMIT = 30  # chats whose messages are read a poll
MESSAGES = 15  # the last messages of a chat that decide it
_lock = threading.Lock()
_state: dict = {"items": [], "ts": 0, "errors": []}
_me: dict = {}  # store name -> my user id


def instances():
    """The Teams sign-ins set up: a tenant and an app each."""
    return [c for c in cfgmod.sources("teams") if c.get("tenant") and c.get("client_id")]


def rules():
    ins = instances()
    return ins[0] if ins else None


def enabled():
    """On while a sign-in is set up and kept (TEAMS-3); TEAMS-7 is asked at every call."""
    return any(connections.teams.signed_in(c) for c in instances())


def plain(body, rules=False):
    """A message's body as plain text: Teams' HTML without its tags, a mention as its name; for the rules (rules=True) a
    mention is one @word, as the common rules read a mention (turn.MENTION_ANY), so "@Jane Smith thanks" is an ack."""
    b = body or {}
    text = b.get("content") or ""
    if (b.get("contentType") or "").lower() == "html":
        if rules:
            text = re.sub(r"<at\b[^>]*>(.*?)</at>", lambda m: " @" + (re.sub(r"\W", "", html.unescape(re.sub(r"<[^>]+>", "", m[1]))) or "x") + " ",
                          text, flags=re.I | re.S)
        text = re.sub(r"<(br|/p|/div)\s*/?>", " ", text, flags=re.I)
        text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return re.sub(r"\s+", " ", text).strip()


def _who(m):
    f = m.get("from") or {}
    return (f.get("user") or f.get("application") or {}).get("displayName") or ""


def conversation(msgs, me):
    """A chat's messages, oldest first, as a conversation for turn.waits: system events and deleted messages are not
    words; an app's message (a bot, CONV-3) is a bot's; whom a word mentions comes from its mentions, by user id."""
    said = []
    for m in msgs:
        if m.get("messageType") != "message" or m.get("deletedDateTime"):
            continue
        f = m.get("from") or {}
        ids = {((x.get("mentioned") or {}).get("user") or {}).get("id") for x in m.get("mentions") or []} - {None}
        said.append({"who": _who(m), "text": plain(m.get("body"), rules=True), "shown": plain(m.get("body")), "mine": (f.get("user") or {}).get("id") == me,
                     "bot": bool(f.get("application")) and not f.get("user"), "to_me": me in ids, "to_others": bool(ids - {me}),
                     "when": m.get("createdDateTime"), "raw": m})
    return {"messages": said}


def group(conv, ask):
    """'me' when the chat waits for me, 'chat' when its last word is someone else's news, else None."""
    if turn.waits(conv, turn.Rules(ask=ask)):
        return "me"
    return "chat" if turn.waits(conv, turn.Rules()) else None


def _where(chat, last):
    if chat.get("topic"):
        return chat["topic"]
    return "@" + _who(last) if chat.get("chatType") == "oneOnOne" else "group chat"


def _q(path, **q):
    """A Graph path with its OData query."""
    return path + "?" + urllib.parse.urlencode(q, safe="$/,")


def poll_instance(conf, ii, ask, now):
    t = connections.teams
    store = t.store(conf)
    if store not in _me:
        _me[store] = t.get(conf, _q("/me", **{"$select": "id"}))["id"]
    me = _me[store]
    since = now - 86400 * float(conf.get("days", 3))
    chats = t.get(conf, _q("/me/chats", **{"$expand": "lastMessagePreview", "$orderby": "lastMessagePreview/createdDateTime desc",
                                           "$top": "50"})).get("value") or []
    items, read = [], 0
    for c in chats:
        last = c.get("lastMessagePreview") or {}
        when = _epoch(last.get("createdDateTime"))
        if when is None or when < since:
            break  # newest first: the rest are older
        if last.get("isDeleted") or ((last.get("from") or {}).get("user") or {}).get("id") == me:
            continue  # my last word: nothing waits, nothing new
        if read >= CHAT_LIMIT:
            break
        read += 1
        msgs = (t.get(conf, _q(f"/me/chats/{urllib.parse.quote(c['id'], safe='')}/messages",
                               **{"$top": str(MESSAGES), "$orderby": "createdDateTime desc"})).get("value") or [])[::-1]
        conv = conversation(msgs, me)
        g = group(conv, ask)
        if not g:
            continue
        word = next(w for w in reversed(conv["messages"]) if not w["mine"])
        text = word["shown"]
        hit = next((r.pattern for r in ask if r.search(text)), None)
        where = _where(c, word["raw"])
        items.append({"id": c["id"], "kind": "teams", "src": "teams", "inst": ii, "key": where, "where": where,
                      "title": text[:160] or "(no text)", "url": c.get("webUrl") or "", "who": word["who"],
                      "when": word["when"], "group": g, "urgent": g == "me", "sub": f"{word['who']}: {text[:300]}",
                      "sig": word["raw"].get("id") or word["when"],
                      "why": {"kind": "chat", "chat_type": c.get("chatType"), "asks_pattern": hit}})
    return items


def _epoch(s):
    if not s:
        return None
    try:
        return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S"))  # UTC, whatever the local summer time
    except ValueError:
        return None


def poll():
    errors, items = [], []
    now = time.time()
    for ii, conf in enumerate(instances()):
        if not connections.teams.signed_in(conf):
            continue
        try:
            ask = [re.compile(a, re.I) for a in questions.ask_patterns(conf.get("ask_patterns"))]  # CONV-8
            items += poll_instance(conf, ii, ask, now)
        except Exception as e:  # off (TEAMS-7) or failed: its items go, the reason is said (never kept from before)
            errors.append("Teams: " + cfgmod.err_text(e))
    items.sort(key=lambda i: i["when"] or "", reverse=True)
    items.sort(key=lambda i: GROUPS.index(i["group"]))
    with _lock:
        _state.update(items=items, ts=time.time(), errors=errors)


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "groups": GROUPS, "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled()}


def refresh_soon():
    FEED.refresh_soon()


FEED = feed.register(feed.Feed("teams", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: rules(), interval=120, minimum=60, generic=True))
