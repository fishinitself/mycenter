"""ACT-10..ACT-12. Clocks, groups, local days and the timeline endpoint."""
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from home import TMP
from mycenter.board import timeline
from mycenter.rules import reports
from mycenter.sessions import activity


def lane(a, b, *keys, kind="work", recaps=()):
    return {"spans": [dict(start=a, end=b, tasks=keys, kind=kind, recaps=recaps)]}


def focus(a, b, key, source="manual"):
    return dict(start=a, end=b, task=key, source=source)


class Reports(unittest.TestCase):
    def test_parallel(self):
        lanes = [lane(0, 1800, "ABC-1", recaps=["Done"]), lane(0, 1800, "ABC-1", recaps=["Done"]),
                 lane(1800, 1900, "ABC-1", kind="human"), lane(1900, None, kind="gap")]
        data = reports.summarize([0, 86400], lanes, [focus(0, 600, "ABC-1")])
        r = data["total"]
        self.assertEqual((r["work"], r["active"], r["peak"]), (3600, 1800, 2))
        self.assertEqual((r["focus"], r["manual"], r["human"], r["elapsed"]), (600, 600, 100, 1900))
        self.assertEqual(data["tasks"][0]["recaps"], ["Done"])
        self.assertEqual(data["projects"][0]["keys"], ["ABC"])

    def test_links_and_groups(self):
        data = reports.summarize([0, 100], [
            lane(0, 5, "ABC-1", "ABC-2"), lane(5, 15, "ABC-2", "ABC-1"),
            lane(15, 20, "ABC-1", "XYZ-2"), lane(20, 35, "org/repo#42"), lane(35, 40),
            lane(40, 50, kind="tool"), lane(50, 80, kind="external")], [])
        self.assertEqual(data["total"]["peak"], 1)
        self.assertEqual({tuple(r["keys"]): r["work"] for r in data["projects"]},
                         {("ABC",): 15, ("ABC", "XYZ"): 5, ("org/repo",): 15, (): 5})
        for rows in ("tasks", "projects", "days"):
            for kind in ("work", "focus", "manual", "human", "tool", "external", "switches"):
                self.assertEqual(sum(r[kind] for r in data[rows]), data["total"][kind])

    def test_switches(self):
        spans = [focus(0, 4, "ABC-1"), focus(5, 8, "ABC-1"), focus(9, 10, "ABC-2", "prompt"),
                 focus(10, 11, ""), focus(11, 12, "ABC-3"), focus(12, 14, "", "exclude"),
                 focus(15, 18, "ABC-4"), focus(20, 22, "XYZ-2")]
        data = reports.summarize([0, 20, 40], [], spans)
        self.assertEqual([x["switches"] for x in data["days"]], [1, 0])
        self.assertEqual((data["total"]["focus"], data["total"]["manual"]), (15, 14))
        self.assertEqual(sum(x["switches"] for x in data["tasks"]), 1)

    def test_short_day(self):
        data = reports.summarize([0, 86400, 47*3600], [lane(86300, 86500), lane(86400, 86500)],
                                 [focus(86399, 86410, "ABC-1"), focus(86410, 86415, "ABC-3")])
        self.assertEqual([d["work"] for d in data["days"]], [100, 200])
        self.assertEqual([d["focus"] for d in data["days"]], [1, 15])
        self.assertEqual([d["switches"] for d in data["days"]], [0, 1])

    def test_request(self):
        with tempfile.TemporaryDirectory(dir=TMP) as root, patch.object(timeline.config, "DATA", root), \
                patch.object(timeline.agents.claude, "on", return_value=True), patch.object(timeline.agents.codex, "on", return_value=True), \
                patch.object(timeline.recaps, "steps", return_value=[dict(sid="a", cutoff=60, done="Fixed")]):
            with closing(activity.Store(Path(root) / "activity.db")) as store, store.db:
                for agent, sid in [("claude", "a"), ("codex", "b")]:
                    store.db.execute("INSERT INTO logs(path,agent,sid) VALUES(?,?,?)", (sid, agent, sid))
                    for at, kind in [(10, "started"), (60, "completed"), (90, "started")]:
                        store.db.execute("INSERT INTO events VALUES(?,?,0,?,?,NULL)", (sid, at, at, kind))
            body = {"bounds": [0, 86400]}
            report = timeline.report(body)
            self.assertEqual(report["total"]["work"], 100)
            self.assertEqual(report["gaps"], 2)
            self.assertEqual(report["tasks"][0]["recaps"], ["Fixed"])
            with patch.object(timeline.agents.codex, "on", return_value=False):
                self.assertEqual(timeline.report(body)["total"]["work"], 50)
            self.assertEqual(len(timeline.report({"bounds": [n*86400 for n in range(8)]})["days"]), 7)
        for bad in (None, [], [0, 0], [0, 86400, 172800], [0, 9999999], [True, 86400]):
            self.assertTrue(timeline.report({"bounds": bad})["failed"])
