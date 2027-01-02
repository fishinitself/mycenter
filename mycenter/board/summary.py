"""SUM-1..SUM-5 (#561): the Summary page's numbers for a day or a week, from the Activity Log (ACT-1..ACT-4, ACT-13)."""
import os
import re
import time
from contextlib import closing

from .. import agents
from ..rules import summary
from ..sessions import actions, activity, fit
from ..settings import config
from . import base, recaps

LEAD = re.compile(r"^\s*([A-Z][A-Z0-9]*-\d+)\b")


def cut_of(raw, bounds):
    """SUM-6 (#568): the optional cut: an epoch inside the range, else None."""
    try:
        c = float(raw)
    except (TypeError, ValueError):
        return None
    return c if bounds[0] < c <= bounds[-1] else None


def bounds_of(raw):
    """The page sends the local midnights of the range: 2..8 increasing epochs, each day 22..26 h (a DST day is 23 or
    25 h). None when they are not."""
    try:
        b = [float(x) for x in str(raw or "").split(",")]
    except ValueError:
        return None
    if not 2 <= len(b) <= 8 or any(not 22 * 3600 <= y - x <= 26 * 3600 for x, y in zip(b, b[1:])):
        return None
    return b


def ses_key(e, linked, name=None):
    """M-0, CARD-41 as the page's sesKey: the key it took, else the key its name begins with, else its first own key:
    one that names its work (M-1: its name, title, branch, first word, the issues it wrote). A key only mentioned in
    the dialogue never chooses."""
    if linked:
        return linked[0]
    if e is None:
        return None
    text = fit.named(name, e.title, e.branch, e.first_prompt, e.wrote)
    own = [k for k in dict.fromkeys(list(e.wrote or []) + list(e.keys or [])) if fit.key_in(k, text)]
    lead = LEAD.match(name or e.title or "")
    return lead[1] if lead and lead[1] in own else (own[0] if own else None)


def _done(sid, a, b, task, ends):
    """SUM-3: the session's last recap of the task in the range: what it did then, not what it does now. #834: a recap
    tells of the task whose work in the session stopped last before it (summary.owner), never of another; one told again
    later (REC-4 keeps one entry, its first time in "since") still holds the day it was first told. #853: whose it is
    was settled when it was first told: a later telling of the same step moves it to no other task (a task worked on
    between the two tellings is not what it tells of), and adds it to no later day."""
    with recaps._lock:
        recaps._load()
        feed = list(recaps._feed)
    for x in reversed(feed):
        at, since = x.get("at") or 0, x.get("since") or x.get("at") or 0
        if x.get("sid") != sid or since >= b + LEAD_IN or at < a:
            continue
        got = summary.owned(ends, since)  # #861: of the day its work stopped in: one just after midnight is of the day before
        if got and got[1] == task and a <= got[0] < b:
            return x.get("done") or None, x.get("task") or None
    return None, None


LEAD_IN = 86400   # #861: the work before a period read for the owner of a recap written early in it
AFTER = 2 * 3600  # #861: my prompts after a period read for the credit of its last one (it saturates long before)

def view(bounds, cut=None, with_tasks=True):
    """SUM-1..SUM-4: {"days": [...], "tasks": [...]} for the days bounds[i]..bounds[i+1]; {"off": true} with no journal.
    SUM-6 (#568): with cut, the days end there (the previous period up to the hour this one has reached): a day that
    starts after it is left out, the day it falls in ends at it."""
    days = config.get().get("activity_days", 90)
    path = activity.db_path()
    if days == 0 or not os.path.exists(path):
        return {"off": days == 0, "days": [], "tasks": []}
    if cut is not None:
        bounds = [x for x in bounds if x < cut] + [cut] if cut < bounds[-1] else bounds
    a, b = bounds[0], bounds[-1]
    with closing(activity.Store(path)) as store:
        raw = store.intervals(start=a, end=b)
        # #861: the work a day before and after the period, for whose a recap is: one early in it may tell of work before
        # it, one just after it of work in it (a period cut at an hour knows nothing after it)
        lead_in = store.intervals(start=a - LEAD_IN, end=a) + (store.intervals(start=b, end=b + LEAD_IN) if cut is None else [])
        # #861: my prompts from a little before the period (a prompt at 23:58 is my time after midnight) to a little after
        # it (the credit of its last prompt is the gap to the next), so a day and its week count my time alike; a
        # period cut at an hour (SUM-6) knows nothing after it, as today knows nothing after now
        p0, p1 = a - summary.CREDIT - summary.LEAD, b + (AFTER if cut is None else 0)
        prompts = [e["at"] for e in store.events(start=p0, end=p1) if e["kind"] == "started" and ":" not in str(e.get("sid", ""))]  # mine; a subagent's task is not
        # #859: my answer to a session's question (its question tool, a plan) is mine as a prompt is: my time, my workday
        prompts += [i["end"] for i in raw if i.get("by") == "answer" and i["end"] == i["whole"][1] and a <= i["end"] < b
                    and ":" not in str(i.get("sid", ""))]
        prs = store.prs(a, b)
    now = time.time()
    if cut is not None:  # #861, SUM-6: the period before, cut at the hour this one has reached, is read as today is at
        now = cut        # now: a wait for me going on at the cut is open there (no response yet, it stretches the workday)
        raw = [dict(i, open=True) if i["kind"] == "human" and i["end"] == b and (i.get("whole") or (0, b))[1] > b else i for i in raw]
    names = {s["entry"].get("id"): s.get("name") for s in agents.live_sessions(base.INDEX)}
    live = set(names)
    # SUM-1: closed spans; and on the period that holds now, a live session's wait for me still open, up to now: one
    # from before the period too (#832: a wait since last evening counts this morning in a day as in a week)
    # #861: only in the day that holds now (SUM-1: other days never count an open one), in a day as in its week
    today = next((x for x, y in zip(bounds, bounds[1:]) if x <= now < y), a)
    # SUM-8 (#863): a live session's wait on a process or on others still open, the same way
    ivs = [i for i in raw if i["end"] is not None] + [
        dict(i, kind=i["open"], start=max(i["start"], today), end=now, open=True) for i in raw
        if i["end"] is None and i.get("open") in ("human", "external", "others") and i["sid"] in live and i["start"] < now < b]
    out_days = [summary.day(ivs, prompts, x, y, now) for x, y in zip(bounds, bounds[1:])]
    resp = summary.resp_of(out_days)  # SUM-2 (#794): the period's own median, from every response
    long_iv = max(((x, i) for d in out_days if d for x, i in d["resp_ivs"]), default=None, key=lambda p: p[0])
    for d in out_days:
        if d:
            d.pop("resps", None)
            d.pop("resp_ivs", None)
    workdays = [(d["w0"], d["w1"]) for d in out_days if d and d["w0"] is not None]
    st = actions.load_state()
    links, titles = actions.task_links(st), st.get("titles", {})
    with base.INDEX.lock:
        entries = dict(base.INDEX.entries)
    keys = {}

    def key_of(i):
        sid = activity.parent(i["sid"])  # ACT-2a: a subagent works on its session's task
        if sid not in keys:
            keys[sid] = ses_key(entries.get(sid), links.get(sid), titles.get(sid) or names.get(sid))
        return (i.get("tasks") or [None])[0] or keys[sid], sid

    # #834: when each session's work on each task stopped; #861: from a day before the period to a day after it, so a
    # recap written just after midnight tells of the work that stopped before it, and is of that work's day, in a day
    # as in its week
    # SUM-8 (#863): the longest wait I ended, with its task as the rows name it
    longest = long_iv and {"sec": round(long_iv[0]), "key": key_of(long_iv[1])[0], "sid": key_of(long_iv[1])[1]}
    total = summary.totals(out_days, resp, longest)
    if not with_tasks:
        return {"days": out_days, "tasks": [], "worked": 0, "prs": len(prs), "resp": resp, "total": total}
    rows, ends = [], summary.work_ends([i for i in lead_in if i["end"] is not None] + ivs, key_of, a - LEAD_IN, b + LEAD_IN)
    for t in summary.tasks(ivs, workdays, key_of, a, b):
        sids = t.pop("sids")
        lead = sids[0] if sids else None
        e = entries.get(lead)
        done = task = None
        for sid in sids:
            done, task = _done(sid, a, b, t["key"] or "~" + sid, ends.get(sid, {}))
            if done:
                break
        rows.append(dict(t, n=len(sids), live=any(s in live for s in sids), done=done, task=task,
                         ses={"id": lead, "title": titles.get(lead) or names.get(lead) or (e and e.title) or None,
                              "ai_title": e and e.ai_title or None,
                              "first_prompt": ((e and e.first_prompt) or "")[:60]}))
    return {"days": out_days, "tasks": rows, "worked": sum(1 for r in rows if r.get("key")), "prs": len(prs), "resp": resp,  # SUM-7: tasks worked on, once
            "total": total}
