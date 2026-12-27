"""ACT-5. A local calendar day. Return only display fields, never log paths or call IDs."""
import os
from contextlib import closing

from .. import agents
from ..rules import load, reports
from ..rules.attention import epoch
from ..sessions import actions, activity
from ..settings import config
from . import base, human, recaps


def request(body):
    start, end = body.get("start"), body.get("end")
    if not all(type(v) in (int, float) for v in (start, end)) or not 0 < end - start <= 26 * 3600:
        return {"failed": True}
    enabled = {name for name, provider in agents.AGENTS.items() if provider.on()}
    with closing(activity.Store(os.path.join(config.DATA, "activity.db"))) as store:
        focus = human.day(store.db, start, end, enabled)
        intervals = [span for span in store.intervals(start - max(load.WINDOWS) * 60, end)
                     if span["agent"] in enabled]
    # The first window can reach into yesterday. Only today's part belongs on the tracks.
    curves = load.curves(intervals, start, end)
    today = [dict(span, start=max(start, span["start"])) for span in intervals
             if span["start"] >= start or (span["end"] is not None and span["end"] > start)]
    with base.INDEX.lock:
        entries = base.INDEX.entries.copy()
    titles = actions.load_state().get("titles", {})
    return {"rows": rows(today, titles, entries, recaps.steps()), "load": curves, "focus": focus}


def rows(intervals, titles, entries, steps):
    lanes = {}
    for span in intervals:
        agent, sid = span["agent"], span["sid"]
        if (agent, sid) not in lanes:
            entry = entries.get(sid)
            name = titles.get(sid) or getattr(entry, "title", "") or getattr(entry, "ai_title", "")
            lanes[agent, sid] = {"agent": agent, "sid": sid, "name": name, "spans": []}
        lane = lanes[agent, sid]
        lane["spans"].append({k: span[k] for k in ("kind", "start", "end", "tasks")})

    # A slow recap may arrive the following day. Only the time of the words it read is evidence.
    by_sid = {lane["sid"]: lane for lane in lanes.values()}
    for step in steps:
        lane = by_sid.get(step.get("sid"))
        cutoff = epoch(step.get("cutoff"))
        if not lane or cutoff is None or not step.get("done"):
            continue
        for span in reversed(lane["spans"]):
            if span["kind"] == "work" and span["start"] <= cutoff <= span["end"]:
                span.setdefault("recaps", []).append(step["done"])
                lane["name"] = lane["name"] or step.get("name", "")
                break
    return list(lanes.values())


def report(body):
    """ACT-10. Browser-supplied local midnights preserve daylight saving changes."""
    bounds = body.get("bounds")
    if (not isinstance(bounds, list) or len(bounds) not in (2, 8)
            or not all(type(v) is int and abs(v) < 10**11 for v in bounds)
            or not all(22 * 3600 <= b - a <= 26 * 3600 for a, b in zip(bounds, bounds[1:]))):
        return {"failed": True}
    start, end = bounds[0], bounds[-1]
    enabled = {name for name, provider in agents.AGENTS.items() if provider.on()}
    with closing(activity.Store(os.path.join(config.DATA, "activity.db"))) as store:
        store.db.execute("BEGIN")
        focus = human.day(store.db, start, end, enabled)
        intervals = [x for x in store.intervals(start, end) if x["agent"] in enabled]
    lanes = rows(intervals, {}, {}, recaps.steps())
    result = reports.summarize(bounds, lanes, focus["spans"])
    result["focusStart"] = focus["settings"]["cutoff"] if focus["settings"]["days"] else None
    result["gaps"] = sum(not x["complete"] for x in intervals)
    return result
