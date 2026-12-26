"""ACT-5. A day in the journal and the passage behind a bar."""
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from home import TMP
from mycenter.board import history, timeline
from mycenter.sessions import activity, history as dialogue


class Timeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        a = self.root / "projects" / "repo" / "a.jsonl"
        b = self.root / "sessions" / "rollout-b.jsonl"
        for path in (a, b):
            path.parent.mkdir(parents=True)
        a.write_text(''.join(json.dumps({"timestamp": f"1970-01-01T00:00:{sec:02}Z", "type": role,
                     "message": {"content": text, "stop_reason": "end_turn"}}) + "\n"
                     for sec, role, text in [(1, "user", "prompt"), (5, "assistant", "done"),
                                              (20, "user", "next"), (25, "assistant", "finished")]))
        b.write_text(json.dumps({"type": "session_meta", "payload": {"id": "b"}}) + "\n" +
                     ''.join(json.dumps({"timestamp": f"1970-01-01T00:00:{sec:02}Z", "type": "event_msg",
                                         "payload": {"type": kind}}) + "\n"
                             for sec, kind in [(1, "task_started"), (6, "task_complete")]))
        with closing(activity.Store(self.root / "activity.db")) as store:
            store.sync(self.root, self.root)
            store.record_links([("a", 1, ["ABC-1"]), ("b", 1, ["ABC-1"])])

    def day(self, steps, codex=True):
        with patch.object(timeline.config, "DATA", str(self.root)), patch.object(timeline.recaps, "steps", return_value=steps), \
                patch.object(timeline.agents.claude, "on", return_value=True), patch.object(timeline.agents.codex, "on", return_value=codex):
            return timeline.request({"start": 2, "end": 10})["rows"]

    def test_day(self):
        steps = [{"sid": "a", "at": 500, "cutoff": 5, "done": "delayed"},
                 {"sid": "a", "at": 3, "done": "unknown"}, {"sid": "b", "at": 8, "cutoff": 11, "done": "later"}]
        rows = self.day(steps)
        self.assertEqual([r["agent"] for r in rows], ["claude", "codex"])
        self.assertEqual(rows[0]["spans"], [dict(start=2, end=5, tasks=["ABC-1"], kind="work", recaps=["delayed"])])
        self.assertEqual(rows[1]["spans"], [dict(start=2, end=6, tasks=["ABC-1"], kind="work")])
        self.assertNotIn(str(self.root), json.dumps(rows))
        self.assertEqual(len(self.day([], codex=False)), 1)
        rows[0]["spans"][0].pop("recaps")
        self.assertEqual(self.day([]), rows)

    def test_day_with_both_boundaries_outside(self):
        with closing(activity.Store(self.root / "activity.db")) as db:
            spans = db.intervals(start=2, end=4)
            self.assertEqual([(i["start"], i["end"]) for i in spans], [(2, 4), (2, 4)])
            self.assertEqual(db.intervals(start=26, end=40), [])

    def test_passage(self):
        with closing(dialogue.Store(self.root / "dialogue.db")) as db:
            db.sync(self.root, self.root)
            result = history.results(db, {"agent": "claude", "sid": "a", "at": 21}, False)
            self.assertEqual([r["body"] for r in result["messages"] if r["mid"] == result["mid"]], ["next"])
            self.assertEqual(db.nearest("codex", "a", 21), 0)

    def test_load_at_midnight(self):
        # ACT-6. A prior-day session contributes to rolling load without adding a track today.
        with patch.object(timeline.config, "DATA", str(self.root)), patch.object(timeline.agents.claude, "on", return_value=True), \
                patch.object(timeline.agents.codex, "on", return_value=False):
            result = timeline.request({"start": 26, "end": 26 + 23 * 3600})
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["load"]["1"]["work"][0], [26, 9 / 60])
        self.assertEqual(result["load"]["15"]["work"][-1][1], 0)

    def test_invalid_range(self):
        for body in ({}, {"start": 2, "end": 1}, {"start": 1, "end": 999999}):
            self.assertTrue(timeline.request(body)["failed"])
