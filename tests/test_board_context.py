"""CARD-37, CARD-38: evidence for the compact board, through both transcript readers."""
import json
import unittest
from unittest import mock

from home import TMP  # noqa: F401
from mycenter.sessions import assignments, core, codexlog, focus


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

    def test_a_handed_task_is_known_by_its_prompt(self):
        """ASG-19 (#719): through both readers, the prompt a handed task became in the log is known by the task's text:
        one line, several lines, longer than the 500 the card keeps, typed as a paste (its wrapper, its white space);
        another text is not it, and a prompt logged before the hand-over is not it."""
        long = "Fix the flaky test in the parser module. " * 20
        texts = ["Look at ABC-12 please", "Line one\nLine two\n\n  indented", long,
                 "Check this:\n<pasted_content id=\"ab12\">\nsome   pasted\ttext\n</pasted_content>"]
        logged = texts[:3] + ["Check this: some pasted text"]
        for agent in ("claude", "codex"):
            for n, (text, said) in enumerate(zip(texts, logged)):
                with self.subTest(agent=agent, n=n):
                    e = core.Entry(id=agent)
                    ts = "2026-12-30T10:00:%02dZ" % n
                    if agent == "claude":  # a record as Claude Code writes a prompt typed in its terminal
                        e.feed({"type": "user", "userType": "external", "isSidechain": False, "timestamp": ts,
                                "message": {"role": "user", "content": said}}, self.rx)
                    else:
                        log = codexlog.Log()
                        log.state[e.id] = {}
                        log._feed(e, json.dumps({"timestamp": ts, "type": "response_item", "payload": {
                            "type": "message", "role": "user", "content": [{"type": "input_text", "text": said}]}}), self.rx)
                    a = {"pk": core.prompt_key(text), "state": "sent", "history": [["sent", 0]], "prompt0": assignments._ts("2026-12-30T09:00:00Z")}
                    self.assertEqual(assignments.prompt_of(a, e.to_dict()), assignments._ts(ts))
                    self.assertIsNone(assignments.prompt_of({**a, "pk": core.prompt_key("another")}, e.to_dict()))
                    self.assertIsNone(assignments.prompt_of({**a, "prompt0": assignments._ts(ts)}, e.to_dict()), "logged before")
                    self.assertEqual(len(e.last_prompt), min(len(said.strip()), 500) if agent == "claude" else len(said.strip()))

    def test_two_prompts_between_two_looks(self):
        """ASG-19: two tasks typed one after the other, both logged before the board looks again: each finds its own."""
        e = core.Entry(id="claude")
        for n, text in enumerate(("First task", "Second task")):
            e.feed({"type": "user", "timestamp": "2026-12-30T10:00:%02dZ" % n, "message": {"role": "user", "content": text}}, self.rx)
        mk = lambda text: {"pk": core.prompt_key(text), "state": "delivered", "history": [["delivered", 0]], "prompt0": 1}
        self.assertEqual([assignments.prompt_of(mk(t), e.to_dict()) for t in ("First task", "Second task")],
                         [assignments._ts("2026-12-30T10:00:00Z"), assignments._ts("2026-12-30T10:00:01Z")])
        e = core.Entry(id="claude")  # the same text handed twice, both logged: the older takes the older prompt
        for n in range(2):
            e.feed({"type": "user", "timestamp": "2026-12-30T10:00:%02dZ" % n, "message": {"role": "user", "content": "Again"}}, self.rx)
        st = {"assignments": [{**mk("Again"), "id": i, "sid": "s", "path": "tab", "text": "x", "rows": [], "at": 0} for i in ("a", "b")]}
        assignments.advance(st, {"s": {"status": "busy", "entry": e.to_dict()}}, now=10)
        self.assertEqual([a["prompt_at"] for a in st["assignments"]],
                         [assignments._ts("2026-12-30T10:00:00Z"), assignments._ts("2026-12-30T10:00:01Z")])

    def test_choice_is_not_a_title(self):
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            self.feed(e, agent, "Почему в TEST кончается диск?")
            focus.set_goal(e.to_dict(), "Диагностика диска в TEST")
            self.feed(e, agent, "1. Add space. 2. Add logging. Which one?", "assistant")
            for answer in ("1 не вариант", "да", "2", "да давай", "второй вариант", "option 1", "нет, второй"):
                self.feed(e, agent, answer)
                self.assertEqual(self.row(e)["focus"], "Диагностика диска в TEST", answer)
            focus.headlines([], {})
            self.assertEqual(self.row(e)["focus"], "Почему в TEST кончается диск?")
            for topic in ("1 не вариант, проверь сборку клиента", "2 ошибки при входе", "Что такое 1 не вариант?",
                          "нет, займись документацией", "PR #304", "#12", "2026"):
                self.feed(e, agent, topic)
                self.assertEqual(self.row(e)["focus"], topic)

    def test_attachment_envelope(self):
        prefix = "# Files mentioned by the user:\n" + "## screenshot: /tmp/file.png\n" * 30 + "## My request:\n"
        image = '\n<image name="screen" path="/tmp/file.png"></image>'
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            self.feed(e, agent, prefix + "Поправь шрифт" + image)
            self.assertEqual(self.row(e)["focus"], "Поправь шрифт")
            self.assertTrue(e.last_prompt.startswith("# Files"))
            focus.set_goal(e.to_dict(), "Шрифт")
            for follow in ("", "1 не вариант", "да"):
                self.feed(e, agent, prefix + follow + image)
                self.assertEqual(self.row(e)["focus"], "Шрифт")
            self.feed(e, agent, prefix + "Проверь поиск" + image)
            self.assertEqual(self.row(e)["focus"], "Проверь поиск")
            self.feed(e, agent, "Документ с заголовком ## My request: внутри")
            self.assertEqual(self.row(e)["focus"], "Документ с заголовком ## My request: внутри")

    def test_inline_image_placeholders(self):
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            text = "[Image #18] мы кажется мы что-то делали тут? [Image #19]"
            self.feed(e, agent, text)
            row = self.row(e)
            self.assertEqual(row["focus"], "мы кажется мы что-то делали тут?")
            self.assertEqual((e.last_prompt, e.turns[-1]["text"]), (text, text))
            row["name"] = "[Image #18] Settings"
            focus.headlines([row], {agent: {"task": "Review [Image #19] setup buttons"}})
            self.assertEqual((row["focus"], row["board_name"]), ("Review setup buttons", "Settings"))
            self.assertTrue(focus.set_goal(e.to_dict(), "Settings"))
            for follow in ("[Image #20][Image #21]", "[Image #22] да"):
                self.feed(e, agent, follow)
                self.assertEqual(self.row(e)["focus"], "Settings")
            self.feed(e, agent, "Review [PR #18] and [Image #19](https://example.org)")
            self.assertEqual(self.row(e)["focus"], "Review [PR #18] and Image #19")

    def test_unusable_titles(self):
        e = core.Entry(id="blank")
        e.record_prompt("Review search", None)
        for text in ("1 не вариант", "Files mentioned by the user: /tmp/file.png", "# Files mentioned by the user:"):
            self.assertFalse(focus.set_goal(e.to_dict(), text))
            row = {"entry": e.to_dict(), "name": text}
            focus.headlines([row], {"blank": {"task": text}})
            self.assertEqual((row["focus"], row["board_name"]), ("Review search", ""))

    def test_repeated_confirmation_with_identical_signature(self):
        from mycenter.board import recaps
        e = core.Entry(id="repeat")
        e.record_prompt("Investigate disk", "2026-01-01T10:00:00Z")
        e.record_prompt("да", "2026-01-01T10:01:00Z")
        e.last_text_ts = "2026-01-01T10:02:00Z"
        cache = {"repeat": {"task": "Disk", "done": "Checked", "sig": recaps.sig_of(e.to_dict()),
                            "prompt_ts": e.last_prompt_ts}}
        with mock.patch.dict(recaps._cache, cache), mock.patch.object(recaps, "settings", return_value=(True, "")):
            e.record_prompt("да", "2026-01-01T10:03:00Z")
            self.assertEqual(recaps.current_recaps([self.row(e)]), {"repeat": {"task": "Disk", "done": ""}})
            e.record_prompt("Check tests", "2026-01-01T10:04:00Z")
            e.record_prompt("да", "2026-01-01T10:05:00Z")
            self.assertEqual(recaps.current_recaps([self.row(e)]), {"repeat": {"task": "Disk", "done": ""}})

    def test_topic_and_result_expire_separately(self):
        from mycenter.board import recaps
        e = core.Entry(id="test")
        e.record_prompt("Investigate disk space", "2026-01-01T10:00:00Z")
        e.last_text_ts = "2026-01-01T10:01:00Z"
        cache = {"test": {"task": "Disk exhaustion in TEST", "done": "Old result", "sig": recaps.sig_of(e.to_dict())}}
        def draw():
            row = {"entry": e.to_dict(), "lane": "done", "label": {"code": "ready"}}
            focus.headlines([row], recaps.current_recaps([row]))
            return row["focus"], row["focus_detail"]
        with mock.patch.dict(recaps._cache, cache), mock.patch.object(recaps, "settings", return_value=(True, "")):
            e.record_prompt("1 не вариант", "2026-01-01T10:02:00Z")
            e.record_prompt("да", "2026-01-01T10:03:00Z")
            e.visible_reply, e.last_text = True, "New reply"
            self.assertEqual(draw(), ("Disk exhaustion in TEST", "New reply"))
            with mock.patch.object(recaps, "settings", return_value=(False, "")):
                self.assertEqual(draw()[0], "Investigate disk space")
            e.record_prompt("Review auth", "2026-01-01T10:04:00Z")
            e.record_prompt("да", "2026-01-01T10:05:00Z")
            self.assertEqual(draw(), ("Disk exhaustion in TEST", ""))

    def test_live_topic_until_next_regular_recap(self):
        from mycenter.board import recaps
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            self.feed(e, agent, "Check duplicate setup buttons")
            old = {"sig": recaps.sig_of(e.to_dict()), "task": "Duplicate setup buttons", "done": "Old result"}
            def draw(lane="busy", code="working"):
                row = {"entry": e.to_dict(), "lane": lane, "label": {"code": code}}
                focus.headlines([row], recaps.current_recaps([row]))
                return row["focus"], row["focus_detail"]
            with mock.patch.dict(recaps._cache, {agent: old}, clear=True), mock.patch.object(
                    recaps, "settings", return_value=(True, "helper")), mock.patch.object(
                    recaps.modelgate, "call") as call, mock.patch.dict(recaps._pending, clear=True):
                for text in ("и задачу сделай", "Look at PR https://github.com/example/client/pull/42"):
                    self.feed(e, agent, text)
                    self.assertEqual(draw(), ("Duplicate setup buttons", ""))
                self.feed(e, agent, "Run tests?", "assistant")
                self.assertEqual(draw("me", "question"), ("Duplicate setup buttons", "Run tests?"))
                self.assertEqual(draw("done", "ready"), ("Duplicate setup buttons", "Run tests?"))
                recaps._cache[agent] = {"sig": recaps.sig_of(e.to_dict()), "task": "Review client#42",
                                        "done": "Checked diff"}
                self.assertEqual(draw("done", "ready"), ("Review client#42", "Checked diff"))
                focus.set_goal(e.to_dict(), "Check coverage")
                self.assertEqual(draw(), ("Check coverage", ""))
                call.assert_not_called()
                self.assertFalse(recaps._pending)

    def test_local_pr_before_clipping(self):
        for agent in ("claude", "codex"):
            e = core.Entry(id=agent)
            for url in ("https://github.com/example/client/pull/42/files",
                        "https://example.org/" + "a" * 100 + "/projects/ABC/repos/client/pull-requests/42/overview"):
                text = "Look at PR " + url + " today"
                self.feed(e, agent, text)
                self.feed(e, agent, "да")
                self.assertEqual(self.row(e)["focus"], "Look at PR client#42 today")
                self.assertEqual(e.turns[-2]["text"], text)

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
