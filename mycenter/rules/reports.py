"""ACT-10..ACT-12. Aggregate separate clocks without multiplying a session's time by its links."""
import re
from collections import defaultdict
from bisect import bisect_left, bisect_right


def project(key):
    match = re.fullmatch(r"([A-Za-z][A-Za-z0-9_]*)-\d+", key)
    if match:
        return match[1].upper()
    match = re.fullmatch(r"(.+/.+)#\d+", key)
    return match[1] if match else ""


def bucket():
    return dict(work=0, focus=0, manual=0, human=0, tool=0, external=0, switches=0,
                first=None, last=None, recaps=[], changes=[])


def add(row, kind, a, b, manual, switch):
    row[kind] += b - a
    if manual:
        row["manual"] += b - a
    row["switches"] += int(switch)
    row["first"] = min(a, row["first"]) if row["first"] is not None else a
    row["last"] = max(b, row["last"]) if row["last"] is not None else b
    if kind == "work":
        row["changes"].extend(((a, 1), (b, -1)))


def finish(row):
    # At equal timestamps an end precedes a start. Parallel sessions count separately only in work.
    n = peak = active = 0
    prev = None
    for at, delta in sorted(row.pop("changes")):
        if n:
            active += at - prev
        n += delta
        peak = max(peak, n)
        prev = at
    row["peak"] = peak
    row["active"] = active
    first, last = row.pop("first"), row.pop("last")
    row["elapsed"] = last - first if first is not None else 0
    return row


def summarize(bounds, lanes, focus):
    total = bucket()
    days = [bucket() for _ in bounds[1:]]
    tasks, projects = defaultdict(bucket), defaultdict(bucket)

    def record(keys, kind, a, b, manual=False, switch=False, recaps=()):
        keys = tuple(sorted(set(keys)))
        names = {project(key) for key in keys}
        group = tuple(sorted(names)) if "" not in names else ()
        task = tasks[keys]
        proj = projects[group]
        for row in (total, task, proj):
            add(row, kind, a, b, manual, switch)
        for row in (task, proj):
            for text in recaps:
                if text not in row["recaps"]:
                    row["recaps"].append(text)
        i = bisect_right(bounds, a) - 1
        while a < b:
            right = min(bounds[i+1], b)
            add(days[i], kind, a, right, manual, switch)
            switch = False
            a, i = right, i + 1

    for lane in lanes:
        for span in lane["spans"]:
            if span["end"] is not None and span["kind"] in ("work", "human", "tool", "external"):
                record(span["tasks"], span["kind"], span["start"], span["end"], recaps=span.get("recaps", ()))

    previous = ""
    last_day = None
    for span in focus:
        if span["source"] == "exclude":
            previous = ""
            continue
        key = span["task"]
        day = bisect_right(bounds, span["start"]) - 1
        switch = bool(key and previous and key != previous and last_day == day)
        record([key] if key else [], "focus", span["start"], span["end"], span["source"] == "manual", switch)
        previous, last_day = key, bisect_left(bounds, span["end"]) - 1

    def grouped(groups):
        return [dict(finish(row), keys=list(keys)) for keys, row in sorted(groups.items())]

    return {"total": finish(total), "days": [finish(row) for row in days],
            "tasks": grouped(tasks), "projects": grouped(projects)}
