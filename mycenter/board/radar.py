"""RAD-14: what the Radar's top holds, decided once, here. The page draws it from the refs it gets with the state, and
the tool "what waits for me" (MCP-7) tells it; neither decides it again.

An entry is {"ref", "kind", "obj"}: ref is the id a "seen" mark is kept under (M-9: "pr:<key>", "m:<id>",
"f:<feed>:<id>", "c:<id>|<start>"), kind is how the page groups it, obj the object as its source's view gives it."""
import datetime as dt
import calendar, json, os, re, threading, time

from mycenter.settings import config

DAYS = 7  # RAD-10: how far back the strip goes (radar.days)
ACTIONS = ("answer", "review", "mypr", "message", "meeting", "build")  # RAD-11d: what a row wants, its color and its place (RAD-13)
_ACTION = {"cal": "meeting", "pr": "mypr", "review": "review", "mail": "message", "build": "build"}  # any other kind wants an answer


def action_of(kind):
    return _ACTION.get(kind, "answer")


def settings(cfg=None):
    """RAD-13: the Radar's settings, a wrong value read as its default: (days, hide_done, {action: "off"})."""
    r = (cfg if cfg is not None else config.get()).get("radar") or {}
    try:
        days = max(1, int(r.get("days") or DAYS))
    except (TypeError, ValueError):
        days = DAYS
    place = r.get("place") if isinstance(r.get("place"), dict) else {}
    return days, bool(r.get("hide_done")), {a: p for a, p in place.items() if a in ACTIONS and p == "off"}
JOURNAL_PATH = os.path.join(config.DATA, "radar.json")
_jlock = threading.Lock()


def js_str(v):
    """A value as the page's String() writes it (1796125102.0 -> "1796125102"): "seen" signatures are kept so."""
    return str(int(v)) if isinstance(v, float) and v.is_integer() else "" if v is None else str(v)


def epoch(s):
    """A meeting's time as epoch seconds; a time with no zone is local, as the page's Date() reads it."""
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def meetings(cal, now):
    """The meetings that need me now: starting within the reminder or running, and invitations I have not answered
    and that have not ended; not a free or all-day one, not one a rule hides."""
    if not cal.get("enabled"):
        return []
    remind, out = float(10 if cal.get("remind") is None else cal["remind"]) * 60, []  # #828: 0 is at its start
    for e in cal.get("events") or []:
        if e.get("all_day") or e.get("busy") == "Free" or (e.get("attn") or {}).get("action") == "hide":
            continue
        s, end = epoch(e.get("start")), epoch(e.get("end"))
        if s is None or end is None:
            continue
        soon = s - now <= remind and now < end
        if soon or (e.get("unanswered") and end > now):
            out.append({**e, "soon": soon})
    return out


def _entry(ref, kind, obj, sig="", alt=None):
    return {"ref": ref, "kind": kind, "obj": obj, "sig": sig, "alt": alt}


def candidates(prs, mail, cal, feeds, now):
    """Everything that would be on the top, seen or not, in the page's order: meetings, pull requests, mail, the
    feeds' items. What a live session works on is here too (RAD-7 "In work"): the row names the session (refs: sid)."""
    out = [_entry("c:" + (e.get("id") or e.get("subject") or "") + "|" + str(e.get("start")), "cal", e) for e in meetings(cal, now)]
    if prs.get("enabled"):
        out += [_entry("pr:" + p["key"], "pr", p, js_str(p.get("updated"))) for p in prs.get("mine", []) if p.get("needs_me")]
        out += [_entry("pr:" + p["key"], "review", p, js_str(p.get("updated"))) for p in prs.get("reviews", []) if p.get("needs_me")]
    out += [_entry("m:" + m["id"], "mail", m) for m in (mail.get("items", []) if mail.get("enabled") else []) if m.get("needs_me")]
    for name, f in feeds.items():
        for it in f.get("items", []) if f.get("enabled") else []:
            if not it.get("needs_me"):
                continue
            out.append(_entry(f"f:{name}:{it.get('id')}", it.get("kind") or "list", {**it, "feed": name}, it.get("sig") or "", it.get("alt")))
    return out


def at_of(e):
    """RAD-10: the time of the object's last event, where it sits on the strip (a meeting: its start)."""
    o, k = e["obj"], e["kind"]
    if k in ("pr", "review"):
        return float(o.get("updated") or 0) or None
    return epoch(o.get("start") if k == "cal" else o.get("received") if k == "mail" else o.get("when"))


# REC-7: a pull request's news for the session that works on it: what it has to take in, not what it did itself (its
# commits, the builds they made pass, the category they moved it to)
NEWS = ("ev_ci_failed", "ev_conflict", "ev_changes", "ev_comments", "ev_approved")


def news_at(e):
    """REC-7: when the object last had news for its session: a pull request's last such event, else its last event."""
    o = e["obj"]
    if e["kind"] in ("pr", "review") and "events" in o:
        return max((x.get("ts") or 0 for x in o.get("events") or [] if x.get("code") in NEWS and not x.get("mine")), default=0)
    return e["at"]


def stable(e):
    """An object's id that does not change when its list moves it from one pill to another (a list item's id names its
    pill): the journal keeps it by this."""
    o = e["obj"]
    return f"f:{o['feed']}:{o.get('rid') or o.get('id')}" if e["ref"].startswith("f:") else e["ref"]


def present(prs, mail, feeds):
    """Every object the sources show now, waiting or not: {stable id: entry}."""
    out = {}
    for p in (prs.get("mine", []) + prs.get("reviews", [])) if prs.get("enabled") else []:
        out["pr:" + p["key"]] = _entry("pr:" + p["key"], "review" if p.get("role") == "reviewer" else "pr", p, js_str(p.get("updated")))
    for m in mail.get("items", []) if mail.get("enabled") else []:
        out["m:" + m["id"]] = _entry("m:" + m["id"], "mail", m)
    for name, f in feeds.items():
        for it in f.get("items", []) if f.get("enabled") else []:
            e = _entry(f"f:{name}:{it.get('id')}", it.get("kind") or "list", {**it, "feed": name}, it.get("sig") or "", it.get("alt"))
            out[stable(e)] = e
    return out


def strip(waiting, seen, now_objs, journal, now, days=DAYS, prs_read=True):
    """RAD-7, RAD-10: the journal of the strip, and what it shows that does not wait any more. An object that waited and
    is still there but waits no more is done: it stays on the strip, faded, until it passes its end; one that is gone
    from its source (closed, deleted, a meeting) or that a live session's card carries now (in work) leaves.
    RAD-2 review_again: one that waits again after it was done, or after it left its source's list for a while (a pull
    request I reviewed drops out of my reviews until its author asks me again), keeps "back", when the board saw it
    come back: it sits on the strip from then. When it changed after it left (its last event is later), "back" is the
    time of that change, not of the read that saw it (#160: a board that was asleep or offline reads late).
    journal: {stable id: {"state": "waits" | "done" | "left", "back"?: ts, "ts"?: ts}}, changed in place; -> the done entries."""
    end = now - days * 86400
    by = {stable(e): e for e in waiting}
    ids = set(by)
    for i in ids:
        j = journal.get(i) or {}
        if j.get("state") in ("done", "left"):
            at = at_of(by[i]) or 0
            back = at if j.get("ts") and at > j["ts"] else now  # #160: from its change after it left, when it has one
        else:
            back = j.get("back") if j.get("state") == "waits" else None
        journal[i] = {"state": "waits", **({"back": back} if back else {})}
    seen_ids = {stable(e) for e in seen}
    done = []
    for i, j in list(journal.items()):
        if i in ids or i in seen_ids:
            continue
        e = now_objs.get(i)
        if e is None and i.startswith("pr:") and not prs_read:
            continue  # the pull requests are not read yet, or their read failed: nothing is known to have left
        if e is None and i.startswith("pr:") and (j.get("ts") or now) >= end:
            if j.get("state") != "left":
                journal[i] = {"state": "left", "ts": now}  # out of the list for now: remembered for the strip's days
            continue
        if e is None or e["kind"] == "cal" or (e["obj"].get("checked") or {}).get("wants") is False:
            journal.pop(i)  # gone, or not an action: the model check found nothing asked (RAD-12: in the tail "Not an action")
            continue
        if j["state"] == "waits":
            journal[i] = j = {"state": "done", "ts": now}
        at = at_of(e)
        if at is None or at < end:
            journal.pop(i)  # past the strip's end
            continue
        done.append({**e, "at": at, "action": action_of(e["kind"])})
    return done


def is_seen(e, dismissed):
    """M-9: marked seen and not changed since (its signature, or the older id an earlier board gave it: alt)."""
    hit = lambda ref, sig: ref in dismissed and (dismissed[ref].get("sig") or "") == (sig or "")
    a = e.get("alt") or {}
    return hit(e["ref"], e["sig"]) or bool(a.get("did") and hit(a["did"], a.get("dsig")))


def is_later(e, later, now):
    """RAD-7 "Later": put off and not yet due, and the object has not changed since."""
    x = (later or {}).get(e["ref"])
    return bool(x) and (x.get("sig") or "") == (e["sig"] or "") and (x.get("until") or 0) > now


def top(prs, mail, cal, feeds, dismissed, now=None, journal=None, days=DAYS, place=None, later=None, in_work=None):
    """RAD-14: {"top": what waits for me, "seen": what I marked seen of it and of every pull request and mail, "done":
    what waited and is done (RAD-7)}. Each entry has its place on the strip, "at" (RAD-10), and the top's entries
    "old" when it passed the strip's end (the tail "Waiting long", RAD-7 "Old"). journal: the strip's memory, changed in
    place. place: RAD-13, {action: "off"} (not on the Radar)."""
    now, place = now or time.time(), place or {}
    cands, hidden = [], []
    for e in candidates(prs, mail, cal, feeds, now):
        e["action"] = action_of(e["kind"])
        (hidden if place.get(e["action"]) == "off" else cands).append(e)
    seen = [e for e in cands if is_seen(e, dismissed)]
    off = {a for a, p in place.items() if p == "off"}
    refs = {e["ref"] for e in seen}
    more = ([_entry("pr:" + p["key"], "review" if p.get("role") == "reviewer" else "pr", p, js_str(p.get("updated")))
             for p in (prs.get("mine", []) + prs.get("reviews", []) if prs.get("enabled") else [])]
            + [_entry("m:" + m["id"], "mail", m) for m in (mail.get("items", []) if mail.get("enabled") else [])])
    for e in more:  # what is seen and would not be on the top anyway
        e["action"] = action_of(e["kind"])
        if e["ref"] not in refs and e["action"] not in off and is_seen(e, dismissed):
            refs.add(e["ref"])
            seen.append(e)
    end = now - days * 86400
    waiting = [e for e in cands if not is_seen(e, dismissed)]
    put_off = [{**e, "until": later[e["ref"]]["until"]} for e in waiting if is_later(e, later, now)]  # the tail "Later"
    waiting = [e for e in waiting if not is_later(e, later, now)]
    for e in waiting + seen + put_off:
        e["at"] = at_of(e)
    objs = present(prs, mail, feeds)
    journal = journal if journal is not None else {}
    prs_read = not prs.get("enabled") or "ts" not in prs or bool(prs.get("ts")) and not prs.get("errors")
    # #830: what a category switched off hides still waits, for the strip's memory: hiding is no change of the object,
    # so it is not done, and not back when shown again; and it is on no tail of the Radar either
    hidden = [e for e in hidden if not is_seen(e, dismissed) and not is_later(e, later, now)]
    done = [e for e in strip(waiting + hidden, seen + put_off, objs, journal, now, days, prs_read) if e["action"] not in off]
    for e in waiting:
        back = (journal.get(stable(e)) or {}).get("back")
        if back:  # RAD-2 review_again: it came back to me: on the strip from then, or its later events
            e["at"], e["again"] = max(e["at"] or 0, back), True
        e["old"] = e["kind"] != "cal" and (e["at"] or 0) < end
    # RAD-2, RAD-12: a review someone else is on, or asked of a team, is not mine to take: the tail "Others review"
    others = [e for e in waiting if e["kind"] == "review" and not e.get("again") and aside(e["obj"])]
    waiting = [e for e in waiting if e not in others]
    # REC-7: a pull request a live session works on and waits for someone else on (its recap says): the tail "In work";
    # mail and questions to me stay on the strip, as a session cannot answer them for me
    work = [e for e in waiting if action_of(e["kind"]) in ("mypr", "review") and e["obj"].get("card_of") and in_work and in_work(e["obj"]["card_of"], news_at(e))]
    waiting = [e for e in waiting if e not in work]
    whom = getattr(in_work, "waiting", None)
    for e in work:  # REC-7a: whom its session waits for, so the page puts it with people or with builds
        w = whom and whom(e["obj"]["card_of"])
        if w:
            e["wait"] = w
    why = getattr(in_work, "why", None)
    for e in waiting:  # #87: one its session works on says why it is here all the same
        if why and action_of(e["kind"]) in ("mypr", "review") and e["obj"].get("card_of"):
            b = why(e["obj"]["card_of"], news_at(e))
            if b:
                e["back"] = b
    # RAD-12: what the model check dropped (RAD-4), for the tail "Not an action": within the strip's days, not marked seen
    dropped = [{**e, "at": at_of(e), "action": action_of(e["kind"])} for e in objs.values()
               if (e["obj"].get("checked") or {}).get("wants") is False and not is_seen(e, dismissed)]
    dropped = [e for e in dropped if (e["at"] or 0) >= end and place.get(e["action"]) != "off"]
    return {"top": waiting, "seen": seen, "done": done, "dropped": dropped, "later": put_off, "others": others, "work": work}


def aside(pr):
    """RAD-2: a review I am asked through a team, or that another person already approved or asked changes on."""
    return any(r.get("code") in ("others_review", "team_request") for r in pr.get("reasons") or [])


def refs(r):
    """The top and the seen as the page gets them with the state: refs to the objects it has loaded (a meeting with
    whether it is soon)."""
    ref = lambda e: {"ref": e["ref"], "kind": e["kind"], "action": e.get("action") or action_of(e["kind"]), "at": e.get("at"),
                     **({"old": True} if e.get("old") else {}), **({"again": True} if e.get("again") else {}), **({"back": e["back"]} if e.get("back") else {}), **({"wait": e["wait"]} if e.get("wait") else {}),
                     **({"sid": e["obj"]["card_of"]} if e["obj"].get("card_of") else {}),  # the live session that works on it
                     **({"soon": e["obj"].get("soon")} if e["kind"] == "cal" else {})}
    return {"top": [ref(e) for e in r["top"]], "seen": [ref(e) for e in r["seen"]], "done": [ref(e) for e in r.get("done", [])],
            "dropped": [ref(e) for e in r.get("dropped", [])], "others": [ref(e) for e in r.get("others", [])], "work": [ref(e) for e in r.get("work", [])], "later": [{**ref(e), "until": e["until"]} for e in r.get("later", [])],
            "days": r.get("days", DAYS), "hide_done": bool(r.get("hide_done")), "check_error": r.get("check_error") or "",
            "layout": r.get("layout") or [], "tail_pills": r.get("tail_pills") or {},
            "sources": r.get("sources", [])}


def load_journal():
    return config.load_json(JOURNAL_PATH)  # ARCH-22


def save_journal(j):
    config.save_json(JOURNAL_PATH, j)


_CACHE = {"key": None, "at": 0.0, "top": None}
TTL = 15  # seconds: the sessions' links and the minutes of a meeting change the top too, with no new data of a source


def actions_snooze():
    from mycenter.sessions import actions
    return actions.load_state().get("snooze", {})


def _epoch(iso):
    """#828: an ISO time of the board's (UTC, with milliseconds) in epoch seconds, its fraction kept; none: 0."""
    if not iso:
        return 0
    frac = re.search(r"\.(\d+)", iso)
    return calendar.timegm(time.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S")) + (float("0." + frac[1]) if frac else 0)


def work_of(recaps, snooze, now):
    """REC-7 with M-9 (#87): a session that waits for me hands its pull request to "Your turn"; snoozed (till its time, or
    till a recap after the snooze), it is out of Your turn, so the pull request stays on the top: the two are apart."""
    def snoozed(sid):
        sz, asks = snooze.get(sid), recaps.asks_me_since(sid)
        if not sz or asks is None or now >= sz.get("until", 0):
            return False
        return asks <= _epoch(sz.get("set_iso"))
    def work(sid, since=None):
        return recaps.in_work(sid, since) and not snoozed(sid)

    def why(sid, since=None):  # #87: why a pull request its session works on is on the top, not in work
        if snoozed(sid):
            return "snooze"
        at = recaps.recap_at(sid)
        return "news" if at is not None and since and at < since else None
    setattr(work, "why", why)
    setattr(work, "waiting", recaps.waiting)  # REC-7a
    return work


def compute(dismissed, later, now, journal):
    """The top from the sources' current views under the config get() gives (a draft too, CFG-25); journal is changed in
    place."""
    from mycenter.board import recaps, views
    from mycenter.sources import feed
    days, hide_done, place = settings()
    feeds = {f.name: views.feed_out(f.name, f.snapshot()) for f in feed.feeds() if f.generic and f.enabled()}
    r = top(views.pr_view(), views.mail_view(), views.calendar_view(), feeds, dismissed, now, journal, days, place, later,
            work_of(recaps, actions_snooze(), now))
    from mycenter.sources import lists
    return {**r, "days": days, "hide_done": hide_done, "done": [] if hide_done else r["done"],
            "layout": lists.layout(), "tail_pills": lists.tail_pills(r)}  # RAD-21: the tails are built-in lists


def source_states(snapshots, feeds):
    """RAD-19: each source's last finished read for the Radar's head: when it began, and whether it failed (#830: its
    errors as feed.errors_of has them, a crash after a good read too)."""
    from mycenter.sources import feed
    fs = {f.name: f for f in feeds}
    return [{"name": name, "ts": snap.get("ts", 0), "began": fs[name].began if name in fs else 0,
             "failed": bool(feed.errors_of(fs[name], snap) if name in fs else snap.get("errors"))}
            for name, snap in snapshots.items() if snap.get("enabled")]


def now_top(dismissed=None):
    """The top as the board has it now, from the sources' current views. The views are slow: the top is kept while no
    source read anew, the seen marks are the same and TTL has not passed."""
    from mycenter.sessions import actions
    from mycenter.sources import feed, lists, mail, meetings, prs
    if dismissed is None:
        dismissed = actions.load_state().get("dismissed") or {}
    generic = {f.name: f.snapshot() for f in feed.feeds() if f.generic and f.enabled()}
    snapshots = {"prs": prs.snapshot(), "mail": mail.snapshot(), "calendar": meetings.snapshot(), **generic}
    sources = source_states(snapshots, feed.feeds())
    from mycenter.settings import confgate
    later = actions.load_state().get("later") or {}
    from mycenter.board import checks, recaps
    key = (confgate.mtime_version(), checks.version(), recaps.version(), repr(sorted(later.items())), int(time.time() // 60),
           repr(sorted((k, (v or {}).get("sig")) for k, v in dismissed.items())), lists.seen_version(),
           tuple((name, snap.get("ts")) for name, snap in snapshots.items()), sources)
    now = time.time()
    if _CACHE["key"] == key and now - _CACHE["at"] < TTL:
        return _CACHE["top"]
    with _jlock:
        journal = load_journal()
        was = json.dumps(journal, sort_keys=True)
        r = compute(dismissed, later, now, journal)
        r = {**r, "check_error": checks.error(), "sources": sources}
        if json.dumps(journal, sort_keys=True) != was:
            save_journal(journal)
    _CACHE.update(key=key, at=now, top=r)
    return r
