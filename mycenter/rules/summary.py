"""SUM-1..SUM-5 (#561): how I worked with agents over a day or a week, and on which tasks, from the Activity Log.
Pure: intervals and prompt times in, numbers out."""
import statistics

BUCKET = 600          # SUM-2: the strip's step, 10 minutes
VISIT_GAP = 1200      # SUM-1: my prompts closer than 20 minutes are one visit
VISIT_LEAD = 300      # SUM-1: a visit starts 5 minutes before its first prompt (reading what the agent wrote)
RESP_MAX = 4 * 3600   # SUM-1: a wait longer than this is not a response time (I was away)
AGENT = ("work", "tool")


def _clip(a, b, x, y):
    return max(0.0, min(b, y) - max(a, x))


def visits(prompts):
    """SUM-1: my time with the agents, estimated from my prompts: [(start, end)], prompts closer than VISIT_GAP join."""
    out = []
    for p in sorted(prompts):
        if out and p - out[-1][1] < VISIT_GAP:
            out[-1][1] = p
        else:
            out.append([p - VISIT_LEAD, p])
    return [(a, b) for a, b in out]


def _spread(buckets, a, start, end, col, weight=1.0):
    """Add the interval's overlap with each bucket, as a share of the bucket, to column col."""
    n = len(buckets)
    i = max(0, int((start - a) // BUCKET))
    while i < n:
        x = a + i * BUCKET
        if x >= end:
            break
        buckets[i][col] += weight * _clip(x, x + BUCKET, start, end) / BUCKET
        i += 1


def day(intervals, prompts, a, b):
    """SUM-1, SUM-2: one day [a, b). None when I wrote to no agent that day. The workday runs from my first prompt to
    my last: a wait outside it is not mine to answer."""
    ps = sorted(p for p in prompts if a <= p < b)
    if not ps:
        return None
    w0, w1 = ps[0], ps[-1]
    vs = visits(ps)
    n = int(round((b - a) / BUCKET))
    buckets = [[0.0, 0.0, 0.0] for _ in range(n)]
    agent = wait = 0.0
    resp = []
    for i in intervals:
        if i["kind"] in AGENT:
            sec = _clip(a, b, i["start"], i["end"])
            if sec:
                agent += sec
                _spread(buckets, a, max(a, i["start"]), min(b, i["end"]), 0)
        elif i["kind"] == "human":
            s, e = max(a, w0, i["start"]), min(b, w1, i["end"])
            if e > s:
                wait += e - s
                _spread(buckets, a, s, e, 1)
            if w0 <= i["end"] <= w1 and i["end"] - i["start"] < RESP_MAX:
                resp.append(i["end"] - i["start"])
    for s, e in vs:
        _spread(buckets, a, max(a, s), min(b, e), 2)
    you = sum(min(b, e) - max(a, s) for s, e in vs)
    return {"start": a, "end": b, "agent": round(agent), "you": round(you), "wait": round(wait),
            "resp": round(statistics.median(resp)) if resp else None,
            "parallel": round(agent / (w1 - w0 + VISIT_LEAD), 2), "peak": round(max(x[0] for x in buckets), 1),
            "w0": w0, "w1": w1, "buckets": [[round(x, 2) for x in r] for r in buckets]}


def tasks(intervals, workdays, key_of, a, b):
    """SUM-3: per task (or per session with no task): agent time in [a, b) and the waits for me inside my workdays.
    key_of(interval) -> (key or None, sid). An interval counts once, for its first task: parallel work is never
    multiplied by its links."""
    out = {}
    for i in intervals:
        if i["kind"] not in AGENT and i["kind"] != "human":
            continue
        if i["kind"] in AGENT:
            sec = _clip(a, b, i["start"], i["end"])
        else:
            sec = sum(_clip(max(a, x), min(b, y), i["start"], i["end"]) for x, y in workdays)
        if not sec:
            continue
        key, sid = key_of(i)
        t = out.setdefault(key or "~" + sid, {"key": key, "sids": [], "agent": 0.0, "wait": 0.0})
        if i["kind"] in AGENT:
            t["agent"] += sec
            if sid not in t["sids"]:
                t["sids"].append(sid)
        else:
            t["wait"] += sec
    rows = [dict(t, agent=round(t["agent"]), wait=round(t["wait"])) for t in out.values() if t["agent"] >= 60]
    return sorted(rows, key=lambda t: -t["agent"])
