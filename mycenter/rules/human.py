"""ACT-7. One person's clock. Observations are instants, only their bounded tails are estimates."""
from bisect import bisect_right


def focus(signals, edits, busy, links, start, end, idle):
    """Split at every change in evidence. A manual entry takes priority over calendar and estimates."""
    if start >= end:
        return []
    cuts = {start, end}
    for at, _, _, _ in signals:
        cuts.update((at, at + idle))
    for edit in edits:
        cuts.update((edit["start"], edit["end"]))
    for a, b in busy:
        cuts.update((a, b))
    for changes in links.values():
        cuts.update(at for at, _ in changes)
    limits = sorted(t for t in cuts if start <= t <= end)
    stamps = [s[0] for s in signals]
    starts = [e["start"] for e in edits]
    out = []
    for a, b in zip(limits, limits[1:]):
        manual = bisect_right(starts, a) - 1
        if manual >= 0 and a < edits[manual]["end"]:
            edit = edits[manual]
            item = {"source": edit["mode"], "task": edit["task"]}
        else:
            index = bisect_right(stamps, a) - 1
            if index < 0:
                continue
            at, source, agent, sid = signals[index]
            if source == "leave" or a >= at + idle or any(x <= a < y for x, y in busy):
                continue
            tasks = next((keys for stamp, keys in reversed(links.get(sid, [])) if stamp <= a), [])
            item = {"source": source, "at": at, "agent": agent, "sid": sid,
                    "task": tasks[0] if len(tasks) == 1 else ""}
        if out and out[-1]["end"] == a and all(out[-1].get(k) == v for k, v in item.items()):
            out[-1]["end"] = b
        else:
            out.append(dict(item, start=a, end=b))
    return out
