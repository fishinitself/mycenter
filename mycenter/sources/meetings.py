"""Calendar: today's and tomorrow's meetings from Exchange and iCal sources (ical.py: Google, Outlook, iCloud...),
a join link for each, invitations without my answer. A meeting in two calendars (same subject and start) shows once.
Config "calendar": {"interval": 300, "workday": ["09:00", "18:00"], "remind_minutes": 10, "join_patterns": [...]}.
Times stay in UTC here; the page shows them in local time.
"""
import datetime as dt, os, re, sys, threading, time

from ..rules import attention
from ..settings import config as cfgmod
from . import feed
from ..services import connections, exchange
from ..services import ical, issuekeys

DEFAULT_JOIN = [r"https://teams\.microsoft\.com/l/meetup-join/[^\s<>\"']+", r"https://[\w.-]*zoom\.us/j/[^\s<>\"']+",
                r"https://meet\.google\.com/[a-z\-]+", r"https://teams\.microsoft\.com/[^\s<>\"']+"]
_lock = threading.Lock()
_state: dict = {"events": [], "ts": 0, "errors": [], "by_src": {}}  # by_src: the last good events of each calendar
_bodies: dict = {}  # item id -> (change key, join url, body keys)
STATE_PATH = os.path.join(cfgmod.DATA, "calendar.json")  # each calendar's last good events: a restart keeps them
_said = {"line": None}  # the last read summary written to the log (written again only when it changes)


def _saved():
    """ARCH-22: the calendars read before; Unread when the file cannot be read now."""
    d = cfgmod.load_json(STATE_PATH)
    v = d.get("by_src")
    return cfgmod.Unread() if isinstance(d, cfgmod.Unread) else v if isinstance(v, dict) else {}


def _keep(by_src, ok):
    """Write the calendars that were read now (ok) over the saved ones; never over a file that could not be read."""
    saved = _saved()
    if isinstance(saved, cfgmod.Unread):
        return
    try:
        cfgmod.save_json(STATE_PATH, {"by_src": {**saved, **{k: v for k, v in by_src.items() if k in ok}}, "ts": time.time()})
    except OSError:
        pass


def rules():
    c = cfgmod.get().get("calendar")
    return c if isinstance(c, dict) else ({} if c else None)


def calendars():
    """(key, conf) of each calendar to read: Exchange, then the iCal sources."""
    out = [("exchange", None)] if exchange.enabled() else []
    return out + [(ical.source_key(c), c) for c in cfgmod.sources("ical") if c.get("url")]


def enabled():
    return rules() is not None and bool(calendars())


def _z(d):
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find(a, b):
    props = "".join(f'<t:FieldURI FieldURI="{f}"/>' for f in (
        "item:Subject", "calendar:Start", "calendar:End", "calendar:Location", "calendar:MyResponseType",
        "calendar:IsCancelled", "calendar:LegacyFreeBusyStatus", "calendar:IsAllDayEvent", "calendar:Organizer"))
    out = connections.exchange.call(f'<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:AdditionalProperties>'
                        f'{props}</t:AdditionalProperties></m:ItemShape><m:CalendarView StartDate="{a}" EndDate="{b}"/>'
                        f'<m:ParentFolderIds><t:DistinguishedFolderId Id="calendar"/></m:ParentFolderIds></m:FindItem>')
    return re.findall(r"<t:CalendarItem>(.*?)</t:CalendarItem>", out, re.S)


def _details(items, join_rx, key_rx):
    """Join link and issue keys from the bodies of items not seen yet (or changed)."""
    need = [(i, ck) for i, ck in items if _bodies.get(i, (None,))[0] != ck]
    for n in range(0, len(need), 20):
        chunk = "".join(f'<t:ItemId Id="{i}" ChangeKey="{ck}"/>' for i, ck in need[n:n + 20])
        out = connections.exchange.call('<m:GetItem><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:BodyType>Text</t:BodyType>'
                            '<t:AdditionalProperties><t:FieldURI FieldURI="item:Body"/><t:FieldURI FieldURI="calendar:Location"/>'
                            f'</t:AdditionalProperties></m:ItemShape><m:ItemIds>{chunk}</m:ItemIds></m:GetItem>')
        for x in re.findall(r"<t:CalendarItem>(.*?)</t:CalendarItem>", out, re.S):
            iid, ck = exchange.item_id(x)
            text = exchange.field(x, "Location") + "\n" + exchange.field(x, "Body")
            url = next((m.group(0) for rx in join_rx for m in [rx.search(text)] if m), None)
            _bodies[iid] = (ck, url, list(dict.fromkeys(key_rx.findall(text)))[:6])


def _exchange(a, b, join_rx, key_rx, errors):
    raw = _find(_z(a), _z(b))
    ids = [exchange.item_id(x) for x in raw]
    try:
        _details([i for i in ids if i[0]], join_rx, key_rx)
    except Exception as e:
        errors.append(cfgmod.err_text(e))
    events = []
    for x, (iid, ck) in zip(raw, ids):
        subj = exchange.field(x, "Subject")
        cancelled = exchange.field(x, "IsCancelled") == "true" or subj.lower().startswith(("canceled:", "cancelled:"))
        resp = exchange.field(x, "MyResponseType")
        if cancelled or resp == "Decline":
            continue
        _, url, body_keys = _bodies.get(iid, (None, None, []))
        events.append({
            "id": iid, "subject": subj, "start": exchange.field(x, "Start"), "end": exchange.field(x, "End"),
            "location": exchange.field(x, "Location"), "response": resp, "busy": exchange.field(x, "LegacyFreeBusyStatus"),
            "all_day": exchange.field(x, "IsAllDayEvent") == "true",
            "organizer": exchange.field(x, "Name") if "<t:Organizer>" in x else "",
            "join": url, "keys": list(dict.fromkeys(key_rx.findall(subj) + body_keys))[:6],
            "web": exchange.web_link(iid, "calendar"),
            "unanswered": resp in ("NoResponseReceived", "Unknown"),
        })
    return events


def _ical(conf, a, b, join_rx, key_rx):
    url = ical.address(conf)
    events = []
    for e in ical.events(ical.fetch(url), a, b, ical.owner(url, conf), ical.source_key(conf)):
        if e["cancelled"] or e["response"] == "Decline":
            continue
        text = "\n".join((e["location"], e["conference"], e["description"]))
        join = next((m.group(0) for rx in join_rx for m in [rx.search(text)] if m), None)
        events.append({
            "id": e["id"], "subject": e["subject"], "start": e["start"], "end": e["end"], "location": e["location"],
            "response": e["response"], "busy": e["busy"], "all_day": e["all_day"], "organizer": e["organizer"], "join": join,
            "keys": list(dict.fromkeys(key_rx.findall(e["subject"]) + key_rx.findall(e["description"])))[:6],
            "web": ical.web_link(url, e["start"]), "unanswered": e["response"] in ("NoResponseReceived", "Unknown"),
        })
    return events


def _same(a, b):
    """#828: one meeting in two calendars (Exchange and an iCal of it): the same subject and start, and no organizer or
    join link that tells them apart (two Syncs at ten with other organizers or links are two)."""
    differ = lambda k: bool(a.get(k)) and bool(b.get(k)) and a[k] != b[k]
    return (a["subject"].strip().lower(), a["start"]) == (b["subject"].strip().lower(), b["start"]) and not differ("organizer") and not differ("join")


def merged(by_src):
    """The meetings of all calendars, each once: one calendar's are all its own (never merged with each other), another
    calendar's copy of one of them is dropped (#828)."""
    events = []
    for evs in by_src.values():  # checked against the calendars before it only: it is added after the check
        events += [ev for ev in evs if not any(_same(ev, x) for x in events)]
    return sorted(events, key=lambda e: e["start"])


def poll():
    rl = rules() or {}
    a, b = ical.window()
    join_rx = [re.compile(p) for p in (rl.get("join_patterns") or DEFAULT_JOIN)]
    key_rx = issuekeys.key_re()
    errors, by_src, ok, said = [], {}, set(), []
    for key, conf in calendars():
        try:
            by_src[key] = _exchange(a, b, join_rx, key_rx, errors) if conf is None else _ical(conf, a, b, join_rx, key_rx)
            ok.add(key)
            said.append(f"{key} {len(by_src[key])}")
        except Exception as e:  # the calendar is unreachable for now: its meetings from the last good read stay (after a restart too)
            errors.append(("Exchange" if conf is None else "iCal " + (conf.get("name") or "")).strip() + ": " + cfgmod.err_text(e))
            with _lock:
                last = _state["by_src"].get(key)
            if last is None:
                last = [x for x in _saved().get(key) or [] if (x.get("end") or "") >= _z(a)]  # still in today and tomorrow
            by_src[key] = last
            said.append(f"{key} failed, kept {len(last)}: {cfgmod.err_text(e)}")
    if ok:
        _keep(by_src, ok)
    line = "calendar: " + "; ".join(said)
    if line != _said["line"]:  # what each calendar gave, in the log when it changes (a meeting missing can be traced)
        _said["line"] = line
        print(time.strftime("%H:%M:%S"), line, file=sys.stderr, flush=True)
    events = merged(by_src)
    with _lock:
        _state.update(events=events, by_src=by_src, ts=time.time(), errors=errors)


def refresh_soon():
    FEED.refresh_soon()


def snapshot():
    rl = rules() or {}
    wd = rl.get("workday") or ["09:00", "18:00"]
    if isinstance(wd, dict):  # the settings window may save it as {"0": ..., "1": ...}
        wd = [wd.get("0") or "09:00", wd.get("1") or "18:00"]
    on = enabled()
    with _lock:  # switched off: no meetings at once, not at the next poll
        return {"events": list(_state["events"]) if on else [], "ts": _state["ts"], "errors": list(_state["errors"]) if on else [], "enabled": on,
                "workday": wd, "remind": int(10 if rl.get("remind_minutes") is None else rl["remind_minutes"])}


attention.register("calendar", lambda e: {"where": "", "who": e.get("organizer"), "key": " ".join(e.get("keys") or []),
                                           "text": e.get("subject"), "state": "", "ts": attention.epoch(e.get("start"))})
attention.items_of("calendar", lambda: snapshot()["events"])

FEED = feed.register(feed.Feed("calendar", poll=lambda: poll(), enabled=lambda: enabled(), snapshot=lambda: snapshot(), rules=lambda: rules(),
                               interval=300, minimum=60))
