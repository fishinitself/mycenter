"""ACT-7..ACT-9. A single human timeline with independent corrections and retention."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from home import TMP
from mycenter.board import human
from mycenter.rules.human import focus
from mycenter.sessions import activity, human as storage


class Focus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = activity.Store(self.root / "activity.db")
        self.addCleanup(self.store.close)
        self.db = self.store.db
        self.now = 1700000000
        for p in (patch.object(human.config, "DATA", str(self.root)), patch.object(human.time, "time", return_value=self.now),
                  patch.dict(human._front, on=False, last=None)):
            p.start()
            self.addCleanup(p.stop)
        self.a = self.root / "projects" / "repo" / "a.jsonl"
        self.b = self.root / "sessions" / "rollout-b.jsonl"
        for path in (self.a, self.b):
            path.parent.mkdir(parents=True)
        self.write(self.b, 0, "session_meta", id="b")

    def write(self, path, sec, kind, **fields):
        stamp = datetime.fromtimestamp(self.now - 600 + sec, timezone.utc).isoformat()
        rec = dict(type=kind, timestamp=stamp)
        if path == self.a:
            rec.update(fields)
        else:
            rec.update(payload=fields)
        with path.open("a") as f:
            f.write(json.dumps(rec) + "\n")

    def day(self, enabled=("claude", "codex")):
        result = human.day(self.db, self.now - 600, self.now + 100, enabled)["spans"]
        return [(x["start"] - self.now + 600, x["end"] - self.now + 600, x["source"], x["task"]) for x in result]

    def edit(self, a, b, mode, task=""):
        return human.change(dict(action="edit", start=self.now - 600 + a, end=self.now - 600 + b,
                                 mode=mode, task=task))["ok"]

    def settings(self, days=30, front=False, calendar=False, erase=False):
        self.assertTrue(human.change(dict(action="settings", days=days, idle=60, front=front,
                                          calendar=calendar, erase=erase))["ok"])

    def test_prompts_and_switches(self):
        self.write(self.a, 0, "user", message={"content": "private text"})
        self.write(self.a, 4, "user", message={"content": [{"type": "tool_result", "content": "output"}]})
        self.write(self.a, 6, "user", isMeta=True, message={"content": "setup"})
        self.write(self.b, 10, "event_msg", type="task_started")
        self.write(self.b, 12, "response_item", type="message", role="user", content=[{"type": "input_text", "text": "<context>"}])
        self.write(self.b, 30, "response_item", type="message", role="user", content=[{"type": "input_text", "text": "hello"}])
        self.write(self.a, 580, "user", message={"content": "recent"})
        self.store.sync(self.root, self.root)
        self.store.record_links([("a", self.now - 590, ["ABC-1"]), ("b", self.now - 590, ["ABC-1", "ABC-2"])])
        self.assertEqual(self.day(), [(0, 10, "prompt", ""), (10, 30, "prompt", "ABC-1"), (30, 90, "prompt", ""),
                                      (580, 600, "prompt", "ABC-1")])
        self.assertEqual(self.day(["codex"]), [(30, 90, "prompt", "")])
        self.assertNotIn(b"private text", (self.root / "activity.db").read_bytes())

    def test_manual_splits_exclude_and_reset(self):
        self.write(self.a, 0, "user", message={"content": "hello"})
        self.store.sync(self.root, self.root)
        before = self.store.events()
        self.assertTrue(self.edit(5, 50, "manual", "ABC-1"))
        self.assertTrue(self.edit(10, 30, "exclude"))
        self.assertTrue(self.edit(15, 20, "auto"))
        self.assertTrue(self.edit(70, 90, "manual"))
        self.assertEqual(self.day(), [(0, 5, "prompt", ""), (5, 10, "manual", "ABC-1"), (10, 15, "exclude", ""),
                                      (15, 20, "prompt", ""), (20, 30, "exclude", ""), (30, 50, "manual", "ABC-1"),
                                      (50, 60, "prompt", ""), (70, 90, "manual", "")])
        self.assertEqual(self.store.events(), before)
        self.assertFalse(self.edit(1, 0, "manual"))
        self.assertFalse(self.edit(1, 601, "manual"))
        self.assertFalse(self.edit(1, 2, "wrong"))
        self.assertFalse(self.edit(1, 2, "manual", "not a key"))

    def test_opt_in_and_calendar(self):
        live = [{"entry": {"id": "a"}, "tty": "tty1"}]
        with patch.object(human.actions, "front", return_value={"front": True, "tty": "tty1"}), \
                patch.object(human.time, "time", return_value=self.now - 600):
            human.observe(live, True)
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM foreground").fetchone()[0], 0)
            self.settings(front=True, calendar=True)
            human.observe(live, True)
            human.observe(live, True)
        with patch.object(human.time, "time", return_value=self.now - 550):
            human.observe(live, False)
        busy = {"start": self.now - 590, "end": self.now - 580, "subject": "private meeting"}
        with patch.object(human.meetings, "snapshot", return_value={"enabled": True, "events": [busy, dict(busy, end=self.now, busy="Free")]}):
            human.refresh(self.db)
        self.assertEqual(self.day(), [(0, 10, "front", ""), (20, 50, "front", "")])
        self.assertTrue(self.edit(10, 20, "manual"))
        self.assertEqual(self.day()[1], (10, 20, "manual", ""))
        self.assertNotIn(b"private meeting", (self.root / "activity.db").read_bytes())
        self.settings()
        self.assertEqual(self.day(), [(10, 20, "manual", "")])

    def test_erase_and_replay(self):
        self.write(self.a, 0, "user", message={"content": "hello"})
        self.store.sync(self.root, self.root)
        self.assertTrue(self.edit(20, 40, "manual"))
        self.settings(erase=True)
        self.write(self.a, 0, "user", message={"content": "hello"})
        self.store.sync(self.root, self.root)
        self.assertEqual(self.day(), [])
        self.assertTrue(self.store.events())
        self.settings(days=0)
        self.assertFalse(self.edit(10, 20, "manual"))

    def test_prune(self):
        self.write(self.a, 0, "user", message={"content": "hello"})
        self.store.sync(self.root, self.root)
        self.assertTrue(self.edit(20, 40, "manual"))
        with self.db:
            storage.prune(self.db, self.now + 31 * 86400)
        for table in ("prompts", "corrections"):
            self.assertEqual(self.db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0], 0)

    def test_upgrade_reindexes_without_duplicating_activity(self):
        self.write(self.a, 0, "user", message={"content": "hello"})
        self.store.sync(self.root, self.root)
        original = self.store.events()
        with self.db:
            self.db.execute("DELETE FROM prompts")
            self.db.execute("DELETE FROM human_settings")
        storage.prepare(self.db)
        self.store.sync(self.root, self.root)
        self.store.sync(self.root, self.root)
        self.assertEqual(self.day(), [(0, 60, "prompt", "")])
        self.assertEqual(self.store.events(), original)

    def test_disabled_period_does_not_return(self):
        with patch.object(human.time, "time", return_value=self.now - 500):
            self.settings(days=0)
        self.write(self.a, 300, "user", message={"content": "while off"})
        self.settings()
        self.store.sync(self.root, self.root)
        self.assertEqual(self.day(), [])
        self.assertEqual(len(self.store.events()), 1)

    def test_midnight_and_idle(self):
        signals = [(10, "prompt", "claude", "a"), (80, "prompt", "codex", "b")]
        result = focus(signals, [], [], {}, 20, 120, 60)
        self.assertEqual([(x["start"], x["end"]) for x in result], [(20, 70), (80, 120)])
