"""SUM-1..SUM-5 (#561): how I worked with agents over a day or a week, and on which tasks, from the Activity Log.
Pure: intervals and prompt times in, numbers out."""
import statistics

import math, time

BUCKET = 600          # SUM-2: the strip's step, 10 minutes
DAY_SLOTS = 86400 // BUCKET  # #834: a day's strip: the local clock's 24 hours
LEAD = 120            # SUM-1 (#567): writing a prompt: 2 minutes before it
CREDIT = 600          # SUM-1 (#567): the most a gap after a prompt adds to my time (reading, thinking): 10 minutes
TAU = 480             # SUM-1 (#567): how fast that credit saturates: 8 minutes
AGENT = ("work", "tool")
GOING = ("work", "tool", "delegate", "external")  # SUM-1b (#667): a session's work goes on without me


def _peak(spans):
    """SUM-1a (#667): the most spans at one moment (not a bucket's average); a span that ends where one starts is not
    beside it."""
    c = best = 0
    for _, d in sorted([(x, 1) for x, _ in spans] + [(y, -1) for _, y in spans], key=lambda e: (e[0], e[1])):
        c += d
        best = max(best, c)
    return best


def _merge(spans):
    out = []
    for x, y in sorted(spans):
        if out and x <= out[-1][1]:
            out[-1][1] = max(out[-1][1], y)
        else:
            out.append([x, y])
    return [(x, y) for x, y in out]


def _clip(a, b, x, y):
    return max(0.0, min(b, y) - max(a, x))


def credit(gap):
    """SUM-1 (#567): how much of a gap after my prompt is mine: all of a short one, then less and less, never over
    CREDIT; smooth, so a minute more between prompts never changes my time by more than a minute."""
    return min(gap, CREDIT * (1 - math.exp(-gap / TAU)))


def presence(prompts):
    """SUM-1 (#567): my time with the agents, estimated from my prompts to any of them: LEAD before each prompt and the
    credit of the gap after it (the last one: the full CREDIT), overlaps merged: [(start, end)]."""
    ps = sorted(prompts)
    spans = sorted((p - LEAD, p + credit(ps[i + 1] - p if i + 1 < len(ps) else math.inf)) for i, p in enumerate(ps))
    out = []
    for x, y in spans:
        if out and x <= out[-1][1]:
            out[-1][1] = max(out[-1][1], y)
        else:
            out.append([x, y])
    return [(x, y) for x, y in out]


def _inside(x, y, spans):
    """How much of [x, y) lies inside the sorted, disjoint spans."""
    return sum(_clip(x, y, s, e) for s, e in spans if s < y and e > x)


def _union(spans):
    out = []
    for x, y in sorted(spans):
        if out and x <= out[-1][1]:
            out[-1][1] = max(out[-1][1], y)
        else:
            out.append([x, y])
    return sum(y - x for x, y in out)


def _offset(t):
    """The local clock's offset from UTC at a time, in seconds (it moves when the clocks change)."""
    return time.localtime(t).tm_gmtoff


def _spread(buckets, a, start, end, col, weight=1.0):
    """Add the interval's overlap with each bucket, as a share of the bucket, to column col. #834: a bucket is a slot of
    the local clock (the day's strip is 24 hours of it): on the day the clocks go forward its skipped hour stays empty,
    on the day they go back its repeated hour adds to the same slots."""
    n, base = len(buckets), _offset(a)
    i = max(0, int((start - a) // BUCKET))
    while True:
        x = a + i * BUCKET
        if x >= end:
            break
        slot = int((x - a + _offset(x) - base) // BUCKET)
        if slot >= n:
            break
        buckets[slot][col] += weight * _clip(x, x + BUCKET, start, end) / BUCKET
        i += 1


def day(intervals, prompts, a, b, now=None):
    """SUM-1, SUM-2: one day [a, b); None with neither agent work nor a prompt of mine. My workday runs from my first
    prompt to my last; a wait outside it is not mine to answer, and a day with no prompt has none (#567). On the day of
    now, a wait for me still open (its end is now, "open") stretches my workday to now: a session waits for me now."""
    ps = sorted(p for p in prompts if a <= p < b)
    me = [(max(a, x), min(b, y)) for x, y in presence(prompts) if y > a and x < b]
    w0, w1 = (ps[0], ps[-1]) if ps else (None, None)
    if ps and now is not None and a <= now <= b and any(i.get("open") and i["kind"] == "human" for i in intervals):
        w1 = max(w1, now)
    n = DAY_SLOTS  # #834: the local clock's 24 hours, whatever the day's length
    buckets = [[0.0, 0.0, 0.0] for _ in range(n)]
    agent = alone = in_day = wait = process = others = 0.0
    waits, resp, spans = [], [], []
    for i in intervals:
        if i["kind"] in AGENT:
            x, y = max(a, i["start"]), min(b, i["end"])
            if y > x:
                agent += y - x
                spans.append((x, y))
                alone += y - x - _inside(x, y, me)
                if ps:
                    in_day += _clip(w0, w1, x, y)
                _spread(buckets, a, x, y, 0)
        elif i["kind"] == "human" and ps:
            s, e = max(a, w0, i["start"]), min(b, w1, i["end"])
            if e > s:
                wait += e - s
                waits.append((s, e))
                _spread(buckets, a, s, e, 1)
            # #836: a response is a whole wait, once: counted by its last piece (a task link or the period's start may
            # have cut it), at its own length; an open one has none yet. #859: whatever other calls' results cut it,
            # and only when I ended it (my prompt, my answer to its question): a wait the agent left by itself is none
            # #863: at its whole length, however long (a question of last evening answered this morning is one)
            w_start, w_end = i.get("whole") or (i["start"], i["end"])
            if not i.get("open") and i.get("by") in ("prompt", "answer") and i["end"] == w_end and w0 <= w_end <= w1:
                resp.append((w_end - w_start, i))
        elif i["kind"] in ("external", "others") and ps:  # SUM-8 (#863): the other waits, inside my workday as mine are
            sec = _clip(max(a, w0), min(b, w1), i["start"], i["end"])
            if i["kind"] == "external":
                process += sec
            else:
                others += sec
    if not agent and not ps:
        return None
    for s, e in me:
        _spread(buckets, a, s, e, 2)
    # SUM-1b (#667): sessions in progress: each session's (its subagents' too) work, tool and process waits, merged
    per = {}
    for i in intervals:
        if i["kind"] in GOING:
            x, y = max(a, i["start"]), min(b, i["end"])
            if y > x:
                per.setdefault(str(i.get("sid")).split(":", 1)[0], []).append((x, y))
    going = [s for v in per.values() for s in _merge(v)]
    going_any = _union(going)
    # SUM-1 (#567): parallel is agent time over the time when at least one agent worked, never below 1
    busy = round(_union(spans))
    return {"start": a, "end": b, "agent": round(agent), "you": round(sum(e - s for s, e in me)), "wait": round(wait),
            "alone": round(alone), "in_day": round(in_day), "waited": round(_union(waits)), "busy": busy,
            "resp": round(statistics.median([x for x, _ in resp])) if resp else None, "resps": sorted(round(x) for x, _ in resp),
            "resp_ivs": resp, "process": round(process), "others": round(others),
            "parallel": round(agent / busy, 2) if busy else 0, "peak": _peak(spans),
            "going_t": round(sum(y - x for x, y in going)), "going_any": round(going_any), "going_peak": _peak(going),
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


def work_ends(intervals, key_of, a, b):
    """#834: per session, per task (a row's key, "~<sid>" with none) when each of its spans of agent work in [a, b)
    ended, whatever its length: {sid: {task: [end, ...]}}."""
    out = {}
    for i in intervals:
        if i["kind"] in AGENT and _clip(a, b, i["start"], i["end"]):
            key, sid = key_of(i)
            out.setdefault(sid, {}).setdefault(key or "~" + sid, []).append(min(b, i["end"]))
    return out


def owned(ends, at):
    """#834: what a session's recap at a time tells of (a recap is written once its turn ended): the work in that session
    that stopped last before it (ends: {task: [end, ...]}), as (its end, its task); None when no work of it came before.
    #861: the recap is of that work's day."""
    return max(((e, k) for k, es in ends.items() for e in es if e <= at), default=None)


def owner(ends, at):
    """#834: the task a session's recap at a time tells of (owned)."""
    best = owned(ends, at)
    return best and best[1]


WORST = 12  # SUM-2: the window of the time I was waited for most: two hours of 10-minute slots


def worst(days):
    """SUM-2: the two hours I was waited for most, over the period's days (None where a day has nothing): {"day": its
    index, "from", "to": its slots}; of equal windows the earliest, cut to the slots that held a wait (#863: a single
    wait 12:00-12:10 is 12:00-12:10, not 10:10-12:10); None with no wait."""
    best = None
    for k, d in enumerate(days):
        if not d:
            continue
        col = [r[1] for r in d["buckets"]]
        for j in range(len(col)):
            s = sum(col[j:j + WORST])
            if s > 0 and (best is None or s > best[0]):
                best = (s, k, j)
    if not best:
        return None
    _, k, j = best
    held = [x for x in range(j, min(j + WORST, len(days[k]["buckets"]))) if days[k]["buckets"][x][1] > 0]
    return {"day": k, "from": held[0], "to": held[-1] + 1}


def totals(days, resp=None, longest=None):
    """SUM-2 (#863): the period's numbers, counted here once and drawn by the page: over the days I worked, the lever
    (none without a prompt of mine: no "×0"), the parallel agents over the steps an agent worked, the wait share inside
    my workdays, the peaks, the usual response (resp_of) and the longest wait I ended (its length and task), the other
    waits, the two hours waited most."""
    ds = [d for d in days if d]
    s = lambda k: sum(d.get(k) or 0 for d in ds)
    agent, you, wait = s("agent"), s("you"), s("wait")
    return {"agent": agent, "you": you, "wait": wait, "alone": s("alone"), "waited": s("waited"),
            "process": s("process"), "others": s("others"),
            "lever": round(agent / you, 2) if you else None, "parallel": round(agent / s("busy"), 2) if s("busy") else 0,
            "share": round(wait / (s("in_day") + wait), 4) if wait else 0, "peak": max([d.get("peak") or 0 for d in ds] + [0]),
            "going": round(s("going_t") / s("going_any"), 2) if s("going_any") else 0,
            "going_peak": max([d.get("going_peak") or 0 for d in ds] + [0]), "resp": resp, "longest": longest,
            "worst": worst(days)}


def resp_of(days):
    """SUM-2 (#794): the usual response over a period: the median of all its responses, never a median of the days'
    medians (nine one-minute answers on Monday and one of an hour on Tuesday is a minute, not an hour)."""
    rs = [x for d in days if d for x in d.get("resps") or ()]
    return round(statistics.median(rs)) if rs else None

