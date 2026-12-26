"""ACT-5. A local calendar day. Return only display fields, never log paths or call IDs."""
import os
from contextlib import closing

from .. import agents
from ..rules.attention import epoch
from ..sessions import actions, activity
from ..settings import config
from . import base, recaps


def request(body):
    start, end = body.get("start"), body.get("end")
    if not all(type(v) in (int, float) for v in (start, end)) or not 0 < end - start <= 26 * 3600:
        return {"failed": True}
    enabled = {name for name, provider in agents.AGENTS.items() if provider.on()}
    with closing(activity.Store(os.path.join(config.DATA, "activity.db"))) as store:
        intervals = store.intervals(start, end)
    with base.INDEX.lock:
        entries = base.INDEX.entries.copy()
    titles = actions.load_state().get("titles", {})
    return {"rows": rows(intervals, enabled, titles, entries, recaps.steps())}


def rows(intervals, enabled, titles, entries, steps):
    lanes = {}
    for span in intervals:
        agent, sid = span["agent"], span["sid"]
        if agent not in enabled:
            continue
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
