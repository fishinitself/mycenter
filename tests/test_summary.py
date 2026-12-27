"""SUM-1..SUM-5 (#561): the Summary's numbers from the Activity Log's intervals and my prompts."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from home import TMP
from mycenter.rules import summary
from mycenter.board import summary as page

H = 3600
DAY = 24 * H


def iv(kind, start, end, sid="a", tasks=()):
    return {"kind": kind, "start": start, "end": end, "sid": sid, "tasks": list(tasks)}


class Numbers(unittest.TestCase):
    def test_example_of_the_epic(self):
        """SUM-1, SUM-2: two agents on one task 10:00-10:30, my prompts at 10:00 and 10:10: 60 agent-minutes,
        two in parallel, my visit 15 minutes."""
        ivs = [iv("work", 10 * H, 10.5 * H, "a"), iv("work", 10 * H, 10.5 * H, "b")]
        d = summary.day(ivs, [10 * H + 300, 10 * H + 600], 0, DAY)
        self.assertEqual(d["agent"], H)
        self.assertEqual(d["you"], 600)  # 5 minutes before the first prompt, to the last
        self.assertEqual(d["peak"], 2.0)
        self.assertEqual(d["buckets"][60][0], 2.0)  # 10:00-10:10: two agents all the step
        self.assertEqual(len(d["buckets"]), 144)

    def test_visits(self):
        """SUM-1: prompts less than 20 minutes apart are one visit."""
        self.assertEqual(summary.visits([1000, 1500, 2600, 9000]), [(700, 2600), (8700, 9000)])  # 1100 s apart: one visit; 6400 s: two
        self.assertEqual(summary.visits([]), [])

    def test_waits_only_inside_my_workday(self):
        """SUM-1: a wait outside my first..last prompt is not mine to answer; the response is the median under 4 h."""
        ivs = [iv("human", 2 * H, 12 * H), iv("human", 12 * H, 12 * H + 60), iv("human", 13 * H, 13 * H + 180),
               iv("human", 14 * H, 20 * H)]
        d = summary.day(ivs, [9 * H, 13.5 * H, 16 * H], 0, DAY)
        self.assertEqual(d["wait"], 3 * H + 60 + 180 + 2 * H)  # 9..12, the two short ones, 14..16
        self.assertEqual(d["resp"], 120)  # 60 and 180; the 10-hour one ended in the day but is not a response
        self.assertEqual(sum(b[1] for b in d["buckets"][:9 * 6]), 0)  # nothing before 9:00

    def test_no_prompt_no_day(self):
        """SUM-1: a day with no prompt of mine is not shown, even when an agent ran."""
        self.assertIsNone(summary.day([iv("work", 1 * H, 2 * H)], [], 0, DAY))

    def test_tool_counts_external_does_not(self):
        """SUM-1: agent time is work and tools (ACT-2); a wait for checks is not work."""
        d = summary.day([iv("tool", 10 * H, 11 * H), iv("external", 11 * H, 15 * H)], [10 * H], 0, DAY)
        self.assertEqual(d["agent"], H)

    def test_clipped_to_the_day(self):
        d = summary.day([iv("work", -H, H)], [H / 2], 0, DAY)
        self.assertEqual(d["agent"], H)


class Tasks(unittest.TestCase):
    def test_rows(self):
        """SUM-3: one row per task by agent time; a span counts once, for its first task; no task: a row per session;
        waits count inside my workdays only."""
        ivs = [iv("work", 0, H, "a", ["ABC-1", "ABC-2"]), iv("work", H, 2 * H, "a", ["ABC-1"]), iv("work", 0, H, "b", ["ABC-2"]),
               iv("human", 2 * H, 4 * H, "a", ["ABC-1"]), iv("work", 0, 30, "c"), iv("work", 0, 600, "d")]
        rows = summary.tasks(ivs, [(0, 3 * H)], lambda i: ((i["tasks"] or [None])[0], i["sid"]), 0, DAY)
        self.assertEqual([(r["key"], r["agent"], r["wait"], r["sids"]) for r in rows],
                         [("ABC-1", 2 * H, H, ["a"]), ("ABC-2", H, 0, ["b"]), (None, 600, 0, ["d"])])  # c: under a minute


class Page(unittest.TestCase):
    def test_bounds(self):
        """SUM-5: 2..8 local midnights, each day 22..26 h: a clock change is 23 or 25 h."""
        self.assertEqual(page.bounds_of("0,86400"), [0, 86400])
        self.assertEqual(page.bounds_of("0,82800,169200"), [0, 82800, 169200])  # 23 h, then 24 h
        for bad in ("", "1", "0,3600", "0,86400,x", ",".join(str(i * DAY) for i in range(9)), "86400,0"):
            self.assertIsNone(page.bounds_of(bad), bad)

    def test_session_key(self):
        """SUM-3, M-0: the key it took, else the key that names its work; a key only mentioned never counts."""
        e = SimpleNamespace(title="Review the login", branch="feat/ABC-7-login", first_prompt="Look at ABC-9 too",
                            wrote=[], keys=["SPEC-5", "ABC-9", "ABC-7"])
        self.assertEqual(page.ses_key(e, None), "ABC-7")  # on its branch; SPEC-5 and ABC-9 are only mentioned
        self.assertEqual(page.ses_key(e, ["XYZ-1"]), "XYZ-1")
        self.assertEqual(page.ses_key(e, None, "ABC-9 Review"), "ABC-9")  # its name begins with it
        self.assertIsNone(page.ses_key(None, None))
        bare = SimpleNamespace(title="Chat", branch=None, first_prompt="hello", wrote=[], keys=["SPEC-5"])
        self.assertIsNone(page.ses_key(bare, None))

    def test_no_journal(self):
        """SUM-5: activity_days 0: the page says the journal is off."""
        with tempfile.TemporaryDirectory(dir=TMP) as d, patch.object(page.config, "DATA", d), \
                patch.object(page.config, "get", return_value={"activity_days": 0}):
            self.assertEqual(page.view([0, DAY]), {"off": True, "days": [], "tasks": []})
            self.assertFalse(Path(d, "activity.db").exists())


if __name__ == "__main__":
    unittest.main()
