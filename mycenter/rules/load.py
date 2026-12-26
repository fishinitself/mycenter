"""ACT-6. Exact trailing averages of recorded session counts, independent of display grouping."""
from collections import defaultdict

WINDOWS = (1, 5, 15)
KINDS = ("work", "human", "tool", "external")


def curves(spans, start, end):
    """Return [time, count] vertices. Between vertices the average is linear."""
    changes = {kind: defaultdict(int) for kind in KINDS}
    for span in spans:
        if span["kind"] in changes and span["complete"]:
            delta = changes[span["kind"]]
            delta[span["start"]] += 1
            delta[span["end"]] -= 1
    return {str(minutes): {kind: average(delta, start, end, minutes * 60) for kind, delta in changes.items()}
            for minutes in WINDOWS}


def average(delta, start, end, seconds):
    # A boundary changes the slope once as it enters the window and again as it leaves.
    slope_changes = defaultdict(int)
    for at, count in delta.items():
        if count:
            slope_changes[at] += count
            slope_changes[at + seconds] -= count
    slope_changes[start] += 0
    slope_changes[end] += 0
    previous = start
    area = slope = 0
    points = []
    for at in sorted(slope_changes):
        if at > end:
            break
        area += slope * (at - previous)
        previous = at
        slope += slope_changes[at]
        if at in (start, end) or (at > start and slope_changes[at]):
            points.append([at, max(0, area / seconds)])
    return points
