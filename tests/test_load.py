"""ACT-6. Trailing averages of agent and wait counts."""
import random
import unittest

from home import TMP  # noqa: F401
from mycenter.rules import load


def span(a, b, kind="work"):
    return {"start": a, "end": b, "kind": kind, "complete": b is not None}


class Load(unittest.TestCase):
    def test_short_parallel_and_gaps(self):
        data = load.curves([span(0, 30), span(0, 30), span(30, None, "gap")], 0, 120)
        self.assertEqual(data["1"]["work"], [[0, 0], [30, 1], [60, 1], [90, 0], [120, 0]])
        self.assertEqual(data["5"]["work"][-1], [120, 0.2])
        self.assertEqual(data["15"]["work"][-1], [120, 1 / 15])

    def test_waits_and_split_work(self):
        spans = [span(0, 15), span(15, 60), span(0, 60), span(0, 30, "tool"),
                 span(30, 45, "human"), span(45, 60, "external"), span(40, None)]
        series = load.curves(spans, 0, 60)["1"]
        self.assertEqual(series["work"], [[0, 0], [60, 2]])
        self.assertEqual([series[k][-1][1] for k in ("human", "tool", "external")], [.25, .5, .25])

    def test_matches_direct_overlap_at_and_between_vertices(self):
        rng = random.Random(549)
        spans = [span(a, a + rng.uniform(0, 400)) for a in (rng.uniform(-900, 600) for _ in range(120))]
        for window, series in load.curves(spans, 0, 600).items():
            seconds = int(window) * 60
            points = series["work"]
            for (a, y), (b, z) in zip(points, points[1:]):
                self.assertLess(a, b)
                for at, expected in ((a, y), ((a + b) / 2, (y + z) / 2), (b, z)):
                    direct = sum(max(0, min(s["end"], at) - max(s["start"], at - seconds)) for s in spans)
                    self.assertAlmostEqual(expected, direct / seconds)
