"""CARD-37, CARD-38: evidence for the compact board, through both transcript readers."""
import json
import unittest
from unittest import mock

from home import TMP  # noqa: F401
from mycenter.sessions import core, codexlog, focus


class BoardContext(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.dict(focus._goals, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.rx = core.Rx()

    def feed(self, entry, agent, text, role="user"):
        if agent == "claude":
            entry.feed({"type": role, "message": {"content": [{"type": "text", "text": text}]}}, self.rx)
        else:
            log = codexlog.Log()
            log.state[entry.id] = {}
            kind = "input_text" if role == "user" else "output_text"
            log._feed(entry, json.dumps({"type": "response_item", "payload": {"type": "message",
                      "role": role, "content": [{"type": kind, "text": text}]}}), self.rx)

    def row(self, e, lane="busy", code="working", **flags):
        row = {"entry": e.to_dict(), "lane": lane, "label": {"code": code, **flags}}
        focus.headlines([row], {})
        return row

    def test_followups_across_refreshes_and_restart(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                e = core.Entry(id=agent)
                self.feed(e, agent, "Проверь **поиск** в [архиве](https://example.org)")
                focus.set_goal(e.to_dict(), "Поиск в архиве")
                for prompt in ("да", "сделай", "Запусти!", "давай интегрируй"):
                    self.feed(e, agent, prompt)
                for _ in range(20):
                    self.feed(e, agent, "Working", "assistant")
                self.assertEqual(self.row(e)["focus"], "Поиск в архиве")
                focus.headlines([], {})
                restored = core.Entry(**e.to_dict())
                self.assertEqual(self.row(restored)["focus"], "Проверь поиск в архиве")
                self.feed(restored, agent, "Запусти сборку клиента")
                self.assertEqual(self.row(restored)["focus"], "Запусти сборку клиента")

    def test_skipped_topic_change_cancels_goal(self):
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            self.feed(e, agent, "Check history")
            focus.set_goal(e.to_dict(), "History")
            self.feed(e, agent, "Review permissions")
            self.feed(e, agent, "run it")
            self.assertEqual(self.row(e)["focus"], "Review permissions")

    def test_no_invented_topic(self):
        for text in ("давай", "go ahead", "lanjut", "συνέχισε", "OK!"):
            self.assertFalse(self.row(core.Entry(id="blank", last_prompt=text))["focus"])
        for text in ("давай обсудим API", "run tests for API", "Continue writing docs", "Окно поиска"):
            self.assertEqual(self.row(core.Entry(id="new", last_prompt=text))["focus"], text)

    def test_current_recap_and_hidden_updates(self):
        e = core.Entry(id="report")
        self.feed(e, "claude", "Review coverage")
        self.feed(e, "claude", "Summary follows", "assistant")
        row = self.row(e, "done", "ready")
        focus.headlines([row], {"report": {"task": "Coverage review", "done": "Three tests missing"}})
        self.assertEqual((row["focus"], row["focus_detail"]), ("Coverage review", "Three tests missing"))
        e.feed({"type": "assistant", "thinkingDisplay": "updates", "message": {"content": [
            {"type": "thinking", "thinking": "Internal update"}]}}, self.rx)
        self.assertFalse(self.row(e, "done", "ready")["focus_detail"])

    def test_detail_by_state(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                e = core.Entry(id=agent)
                self.feed(e, agent, "Check history")
                self.feed(e, agent, "Two options.\nUse **local** search?", "assistant")
                self.assertEqual(self.row(e, "me", "question")["focus_detail"], "Use local search?")
                self.feed(e, agent, "Results " * 20 + "available. Open a PR?", "assistant")
                self.assertEqual(self.row(e, "me", "question")["focus_detail"], "Open a PR?")
                for lane, code in (("me", "permission"), ("me", "status"), ("busy", "working")):
                    self.assertFalse(self.row(e, lane, code)["focus_detail"])
                self.assertFalse(self.row(e, "done", "question", snoozed=True)["focus_detail"])
                self.feed(e, agent, "yes")
                self.assertFalse(self.row(e, "done", "ready")["focus_detail"])
                self.feed(e, agent, "Tests failed.\nSee logs.", "assistant")
                self.assertEqual(self.row(e, "done", "ready")["focus_detail"], "Tests failed.")
                self.feed(e, agent, "Check history", "assistant")
                self.assertFalse(self.row(e, "done", "ready")["focus_detail"])
