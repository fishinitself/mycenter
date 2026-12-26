"""ACT-7..ACT-9. Local-only human focus controls and optional session switches."""
import json
import os
import re
import time
from contextlib import closing

from ..rules import human as rules
from ..rules.attention import epoch
from ..sessions import actions, activity, human
from ..settings import config
from ..sources import meetings

_front = {"on": False, "last": None}


def change(body):
    with closing(activity.Store(os.path.join(config.DATA, "activity.db"))) as store:
        db = store.db
        if body.get("action") == "settings":
            days, idle = body.get("days"), body.get("idle")
            front, calendar = body.get("front"), body.get("calendar")
            if (type(days) is not int or days not in human.RETENTION or type(idle) is not int or idle not in human.LIMITS
                    or type(front) is not bool or type(calendar) is not bool):
                return {"ok": False}
            human.configure(db, days, idle, front, calendar, body.get("erase") is True)
            _front.update(on=bool(days and front), last=None)
            return {"ok": True}
        start, end = body.get("start"), body.get("end")
        mode, task = body.get("mode"), body.get("task", "")
        if (body.get("action") != "edit" or mode not in ("manual", "exclude", "auto")
                or not all(type(v) in (float, int) for v in (start, end)) or not 0 < end - start <= 26 * 3600
                or not isinstance(task, str) or (task and not re.fullmatch(r"[\w./:#-]{1,100}", task))):
            return {"ok": False}
        return {"ok": human.correct(db, start, end, mode, task if mode == "manual" else "")}


def refresh(db):
    prefs = human.settings(db)
    _front["on"] = bool(prefs["front"] and prefs["days"])
    if not prefs["calendar"] or not prefs["days"]:
        return
    snap = meetings.snapshot()
    if not snap.get("enabled"):
        return
    now = time.time()
    with db:
        for event in snap.get("events", []):
            if event.get("all_day") or event.get("busy") == "Free" or event.get("unanswered"):
                continue
            start, end = epoch(event.get("start")), epoch(event.get("end"))
            if start and end and max(start, prefs["cutoff"]) < min(end, now):
                db.execute("INSERT OR REPLACE INTO focus_busy VALUES(?,?)", (max(start, prefs["cutoff"]), min(end, now)))


def observe(live, active):
    """Reuse the board's front terminal signal. No sampling of window titles, keys or other apps."""
    if not _front["on"]:
        return
    front = actions.front() if active else {}
    selected = None
    if front.get("front") and front.get("tty"):
        matches = [(s.get("agent") or "claude", s["entry"]["id"]) for s in live if s.get("tty") == front["tty"]]
        if len(matches) == 1:
            selected = matches[0]
    if selected == _front["last"]:
        return
    with closing(activity.Store(os.path.join(config.DATA, "activity.db"))) as store, store.db:
        store.db.execute("""INSERT OR REPLACE INTO foreground SELECT ?,?,? FROM human_settings
                            WHERE front=1 AND days>0""", (time.time(), *(selected or ("", ""))))
    _front["last"] = selected


def day(db, start, end, enabled):
    prefs = human.settings(db)
    now = time.time()
    start = max(start, prefs["cutoff"])
    end = min(end, now)
    data = {"settings": prefs, "spans": []}
    if start >= end or not prefs["days"]:
        return data
    signals, edits = human.evidence(db, start, end, enabled, prefs)
    links = {}
    for sid in {s[3] for s in signals if s[3]}:
        links[sid] = [(at, json.loads(tasks)) for at, tasks in db.execute(
            "SELECT at,tasks FROM links WHERE sid=? AND at<? ORDER BY at", (sid, end))]
    busy = list(db.execute("SELECT start,end FROM focus_busy WHERE start<? AND end>?", (end, start))) if prefs["calendar"] else []
    data["spans"] = rules.focus(signals, edits, busy, links, start, end, prefs["idle"])
    return data
