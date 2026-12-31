"""Microsoft Teams: what waits for me in my chats and my teams' channels (TEAMS-8..11), read through Microsoft Graph as me (TEAMS-1), only
while Teams may work at all (TEAMS-7: Teams.access() refuses otherwise, and then the feed holds nothing).

Chats: one-to-one, group and meeting chats with a message in the last "days" (`teams[].days`, 3). The list comes
newest first with its last message (`/me/chats?$expand=lastMessagePreview`), so a chat whose last word is mine, or is
older than the window, is not read further; at most CHAT_LIMIT chats are read a poll, each its last MESSAGES messages.

Each chat is a conversation decided by the common rules (turn.waits, CONV-1..CONV-3, CONV-5, CONV-6, CONV-8): it waits
for me ("me") when its last word is someone else's, not an ack, not a bot's, not addressed to others, and mentions me
or asks something; a chat whose last word is someone else's news is in "chat"; the rest are not shown.

Channels (TEAMS-11): the channels of the teams I am in, each its newest threads (a post with its replies, PAGES pages
of 20, until they are older than the window); a thread counts when a word in it mentions me or I wrote in it. It waits
for me ("me") by the same rules; else someone else's news in it is in "mention" (it mentions me) or "thread".

A feed in the common item format (see feed.py).
"""
import calendar, html, os, re, threading, time, urllib.error, urllib.parse

from ..settings import config as cfgmod
from ..services import connections, issuekeys
from ..services.kinds.teams import TeamsError
from ..rules import turn
from . import feed, questions

GROUPS = ["me", "chat", "mention", "thread"]
CHAT_LIMIT = 30  # chats whose messages are read a poll
MESSAGES = 15  # the last messages of a chat that decide it
CHANNEL_LIMIT = 40  # channels read a poll
PAGES = 3  # pages of 20 threads a channel, at most
CHANNELS_EVERY = 3600  # seconds the list of teams and channels is kept
_channels: dict = {}  # store name -> (when read, [(team id, team, channel id, channel)])
_lock = threading.Lock()
_state: dict = {"items": [], "ts": 0, "errors": []}
_me: dict = {}  # store name -> my user id



APPS = ("/Applications/Microsoft Teams.app", "/Applications/Microsoft Teams (work or school).app",
        os.path.expanduser("~/Applications/Microsoft Teams.app"))


def app_url(url):
    """TEAMS-8 (#507): Teams' own link opens the Teams app when it is installed (msteams:), else the web page."""
    web = "https://teams.microsoft.com/"
    if url.startswith(web) and any(os.path.isdir(a) for a in APPS):
        return "msteams:/" + url[len(web):]
    return ""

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


ASK_MAX = 4000  # characters of what waits that go into Ask's task (#511)


def unanswered(conv):
    """What waits, whole (#511): the others' words since my last, oldest first, "who: text" a line; the newest kept when
    longer than ASK_MAX. Ask's task carries it, not the row's cut line."""
    words = []
    for w in reversed(conv["messages"]):
        if w["mine"]:
            break
        words.append(f"{w['who']}: {w['shown']}")
    text = "\n".join(reversed(words))
    return text if len(text) <= ASK_MAX else "…" + text[-(ASK_MAX - 1):]


def keys(conv):
    """The issue keys the conversation names (#516), newest words first, at most six: the map puts the chat beside the
    task it names, as a mail that names it."""
    rx, out = issuekeys.key_re(), []
    for w in reversed(conv["messages"]):
        out += rx.findall(w["shown"] or "")
    return list(dict.fromkeys(out))[:6]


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
                     "bot": not f.get("user"), "to_me": me in ids, "to_others": bool(ids - {me}),  # bot: an app, a connector, none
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
        items.append({"id": c["id"], "kind": "teams", "type": "chat", "src": "teams", "inst": ii, "key": where, "where": where, "to": {"chat": c["id"]},
                      "title": text[:160] or "(no text)", "url": c.get("webUrl") or "", "app_url": app_url(c.get("webUrl") or ""), "who": word["who"],
                      "when": word["when"], "group": g, "urgent": g == "me", "sub": f"{word['who']}: {text[:300]}", "text": unanswered(conv), "keys": keys(conv),
                      "sig": word["raw"].get("id") or word["when"],
                      "why": {"kind": "chat", "chat_type": c.get("chatType"), "asks_pattern": hit}})
    return items + channel_items(conf, ii, me, ask, since)


def _channel_list(conf, now):
    t = connections.teams
    at, chs = _channels.get(t.store(conf), (0, []))
    if now - at > CHANNELS_EVERY:
        chs = []
        for tm in t.get(conf, _q("/me/joinedTeams", **{"$select": "id,displayName"})).get("value") or []:
            path = f"/teams/{urllib.parse.quote(tm['id'], safe='')}/channels"
            for ch in t.get(conf, _q(path, **{"$select": "id,displayName"})).get("value") or []:
                chs.append((tm["id"], tm.get("displayName") or "", ch["id"], ch.get("displayName") or ""))
        _channels[t.store(conf)] = (now, chs)
    return chs[:CHANNEL_LIMIT]


def thread_group(conv, ask):
    """TEAMS-11: 'me' when a thread that mentions me or that I wrote in waits for me; else 'mention' or 'thread' for
    someone else's news in it; None for a thread that is not mine to follow."""
    words = conv["messages"]
    if not any(w["to_me"] or w["mine"] for w in words):
        return None
    if turn.waits(conv, turn.Rules(ask=ask)):
        return "me"
    if not turn.waits(conv, turn.Rules()):
        return None
    return "mention" if any(w["to_me"] for w in words) else "thread"


def channel_items(conf, ii, me, ask, since):
    t = connections.teams
    items = []
    for tid, team, cid, channel in _channel_list(conf, time.time()):
        path = _q(f"/teams/{urllib.parse.quote(tid, safe='')}/channels/{urllib.parse.quote(cid, safe='')}/messages",
                  **{"$top": "20", "$expand": "replies"})
        for _ in range(PAGES):
            try:
                r = t.get(conf, path)
            except (TeamsError, urllib.error.HTTPError):
                break  # a channel that cannot be read (a private one, gone): skip it, not the feed; off (TEAMS-7) stops all
            roots = r.get("value") or []
            for root in roots:
                msgs = [root] + sorted(root.get("replies") or [], key=lambda m: m.get("createdDateTime") or "")
                conv = conversation(msgs, me)
                if not conv["messages"] or (_epoch(conv["messages"][-1]["when"]) or 0) < since:
                    continue
                g = thread_group(conv, ask)
                if not g:
                    continue
                word = next(w for w in reversed(conv["messages"]) if not w["mine"])
                where = f"{team} › {channel}"
                items.append({"id": f"{cid}:{root.get('id')}", "kind": "teams", "type": "chat", "src": "teams", "inst": ii, "key": where,
                              "to": {"team": tid, "channel": cid, "thread": root.get("id")},
                              "where": where, "title": word["shown"][:160] or "(no text)",
                              "url": word["raw"].get("webUrl") or root.get("webUrl") or "",
                              "app_url": app_url(word["raw"].get("webUrl") or root.get("webUrl") or ""), "who": word["who"],
                              "when": word["when"], "group": g, "urgent": g == "me", "sub": f"{word['who']}: {word['shown'][:300]}", "text": unanswered(conv), "keys": keys(conv),
                              "sig": word["raw"].get("id") or word["when"], "why": {"kind": "channel"}})
            nxt = r.get("@odata.nextLink") or ""
            if not roots or not nxt.startswith(t.graph() + "/") or (_epoch(roots[-1].get("createdDateTime")) or 0) < since:
                break  # the window is read; a link to anywhere but Graph is never followed
            path = nxt[len(t.graph()):]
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


def writers():
    """TEAMS-13 (#509): the sign-ins with New chats on, [{inst, name}]: the page's Write in Teams and teams_message."""
    return [{"inst": k, "name": c.get("name") or ""} for k, c in enumerate(instances()) if c.get("new_chats")]


def snapshot():
    with _lock:
        return {"items": list(_state["items"]), "groups": GROUPS, "ts": _state["ts"], "errors": list(_state["errors"]), "enabled": enabled(),
                "write": writers()}


def refresh_soon():
    FEED.refresh_soon()


FEED = feed.register(feed.Feed("teams", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(),
                               rules=lambda: rules(), interval=120, minimum=60, generic=True))
