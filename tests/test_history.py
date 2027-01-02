"""PANE-12, PANE-13: search real transcript shapes, never the user's files."""
import json, os, tempfile, unittest
from pathlib import Path

from home import TMP
from mycenter.sessions import history


def claude(text, role="user"):
    return {"type": role, "message": {"content": [{"type": "text", "text": text}]}}


def codex(text, role="assistant"):
    return {"type": "response_item", "payload": {"type": "message", "role": role,
            "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]}}


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.root / "projects" / "repo" / "old.jsonl"
        self.b = self.root / "archived_sessions" / "rollout-old.jsonl"
        for path in (self.a, self.b):
            path.parent.mkdir(parents=True)
        self.db = history.Store(self.root / "dialogue.db")
        self.addCleanup(self.db.close)

    def write(self, file, *rows, mode="a"):
        with file.open(mode, encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row) + "\n")

    def sync(self, enabled=True):
        self.db.sync(self.root, self.root if enabled else None)

    def test_append_replace_remove(self):
        self.write(self.a, claude("x" * 41000 + " импорт"), claude("Ошибка Gradle исправлена", "assistant"))
        self.sync()
        self.assertEqual(self.db.matches("ИМПОРТ")[0]["role"], "me")
        with self.a.open("ab") as f:
            f.write(json.dumps(claude("Gradle again")).encode()[:10])
        self.sync()
        self.assertEqual(self.db.matches("gradle")[0]["count"], 1)
        with self.a.open("ab") as f:
            f.write(json.dumps(claude("Gradle again")).encode()[10:] + b"\n")
        self.sync()
        self.sync()
        hit = self.db.matches("gradle")[0]
        self.assertEqual(hit["count"], 2)
        self.assertEqual([x["role"] for x in self.db.context("claude", "old", hit["mid"])], ["me", "agent", "me"])
        self.assertEqual(self.db.context("codex", "old", hit["mid"]), [])
        self.write(self.a, claude("new request"), mode="w")
        self.sync()
        self.assertFalse(self.db.matches("gradle"))
        self.assertTrue(self.db.matches("new"))
        self.a.unlink()
        self.sync()
        self.assertFalse(self.db.matches("new"))
        if os.name != "nt":
            self.assertEqual((self.root / "dialogue.db").stat().st_mode & 0o077, 0)

    def test_a_log_rewritten_with_the_same_tail_is_read_anew(self):
        """#844: a log rewritten in place, its first record changed to one of the same length, its old last bytes the
        same, and grown: its old text is gone and the new one found; a print saved before #844 (the tail's alone) still
        takes an append as one."""
        tail = claude("the same last words of it, " + "long enough to fill the 128 bytes the tail print reads " * 2)
        self.write(self.a, claude("alpha first request"), tail)
        self.sync()
        self.assertTrue(self.db.matches("alpha"))
        self.write(self.a, claude("bravo first request"), tail, claude("one more"), mode="w")
        self.sync()
        self.assertFalse(self.db.matches("alpha"))
        self.assertTrue(self.db.matches("bravo"))
        with self.a.open("rb") as f:
            now = history.boundary(f, 200)
        self.assertEqual(len(now), 64)
        self.assertTrue(history.same_boundary(now[32:], now), "a tail-only print of before")
        self.assertFalse(history.same_boundary(now[:32], now))
        self.assertFalse(history.same_boundary(b"", now))

    def test_a_prompt_that_starts_with_a_tag_is_a_prompt(self):
        """#844: my prompt that opens with a tag of its own is indexed; the blocks Codex adds are not."""
        self.write(self.b, {"type": "session_meta", "payload": {"id": "cx"}},
                   codex("<project>mycenter</project> fix the flaky build", "user"),
                   codex("<user_shell_command>ls secretword</user_shell_command>", "user"),
                   codex("<turn_aborted>secretword", "user"), codex("# AGENTS.md instructions for secretword", "user"))
        self.sync()
        self.assertEqual(len(self.db.matches("flaky", role="me")), 1)
        self.assertFalse(self.db.matches("secretword"))

    def test_roles_and_exclusions(self):
        self.write(self.a, claude("hello"), dict(claude("hidden"), isSidechain=True),
                   {"type": "assistant", "message": {"content": [{"type": "thinking", "text": "hidden"}]}},
                   {"type": "user", "message": {"content": [{"type": "tool_result", "content": "hidden"}]}})
        self.write(self.b, {"type": "session_meta", "payload": {"id": "cx"}}, codex("Есть ответ"),
                   codex("<environment_context>hidden", "user"), codex("hello", "user"),
                   {"type": "response_item", "payload": {"type": "function_call_output", "output": "hidden"}},
                   {"type": "event_msg", "payload": {"type": "token_count", "pad": "x"*1100000}})
        self.sync()
        self.assertFalse(self.db.matches("hidden"))
        self.assertNotIn(b"hidden", (self.root / "dialogue.db").read_bytes())
        self.assertEqual(len(self.db.matches("hello", role="me")), 2)
        self.assertFalse(self.db.matches("hello", role="agent"))
        self.assertEqual(self.db.matches("ОТВЕТ")[0]["agent"], "codex")
        self.sync(False)
        self.assertFalse(self.db.matches("ответ"))
        self.write(self.b, {"type": "session_meta", "payload": {"id": "cx", "originator": "mycenter-recap"}},
                   codex("hidden"), mode="w")
        self.sync()
        self.assertFalse(self.db.matches("hidden"))

    def test_literals_and_fallback(self):
        self.write(self.a, claude('a.b foo-bar "quoted"'), claude("foo"), claude("separate"))
        self.sync()
        for fts in (self.db.fts, False):
            self.db.fts = fts
            self.assertEqual(self.db.matches('"quoted" foo-bar')[0]["count"], 1)
            self.assertFalse(self.db.matches("foo separate"))
            self.assertFalse(self.db.matches("* OR %"))
            self.assertTrue(self.db.matches("a.b"))

    def test_groups_and_navigation(self):
        from unittest import mock
        from mycenter.board import history as board
        for n in range(45):
            self.write(self.a.with_name(str(n) + ".jsonl"), claude("find this"), claude("find also this"))
        self.sync()
        live = [{"agent": "claude", "entry": {"id": "test"}, "name": "find this"}]
        with mock.patch.object(board.agents, "live_sessions", return_value=live):
            def ask(**args):
                return board.results(self.db, {"q": "find this", **args}, False)
            rows = ask(scope="all")["items"]
            self.assertEqual([r["scope"] for r in rows], ["live"] + ["archived"] * 6)
            self.assertEqual(len(ask(scope="archived", offset=40)["items"]), 5)
            self.assertEqual(rows[1]["snippet"], "find this")
            result = ask(sid=rows[1]["sid"], agent="claude", hit=2)
            self.assertEqual(result["mid"], result["messages"][1]["mid"])
            self.assertFalse(ask(sid=rows[1]["sid"], agent="claude", hit=3)["messages"])

    def test_scopes_and_rank(self):
        from unittest import mock
        from mycenter.board import history as board
        self.write(self.a, claude("request"), claude("Answer about ABC-1", "assistant"))
        self.write(self.b, {"type": "session_meta", "payload": {"id": "cx"}}, codex("ABC-1 happened here"))
        self.sync()
        live = [{"agent": "claude", "entry": {"id": "old"}, "name": "ABC-1"}]
        with mock.patch.object(board.agents, "live_sessions", return_value=live):
            def ask(q, enabled=True):
                return board.results(self.db, {"q": q}, enabled)["items"]
            self.assertEqual([x["sid"] for x in ask("ABC-1")], ["old", "cx"])
            self.assertEqual(ask("agent:codex is:archived ABC-1")[0]["sid"], "cx")
            self.assertFalse(ask("from:me ABC-1"))
            self.assertFalse(ask("agent:codex", False))
            self.assertEqual(ask("is:live")[0]["title"], "ABC-1")
            self.assertEqual(ask("ABC-1", False)[0]["role"], "agent")
            self.assertEqual(len(ask("")), 2)
            # AG-3, PANE-11 (#376): a closed row says what its agent can do with it: Codex's resume too
            cx = ask("agent:codex ABC-1")[0]
            self.assertEqual(cx["scope"], "archived")
            self.assertIn("resume", cx["caps"])
            self.assertNotIn("caps", ask("is:live")[0])

    def test_a_closed_session_says_it_is_better_handed_over(self):
        """W-10 (#496): a closed Claude session found by the search says whether it is better handed over than resumed,
        as the archive's card does; Codex's never is (CX-13: its thread is not forked), a live one says nothing."""
        from unittest import mock
        from mycenter.board import base, history as board
        from mycenter.sessions import core
        self.write(self.a, claude("request ABC-9"), claude("Answer about ABC-9", "assistant"))
        self.write(self.b, {"type": "session_meta", "payload": {"id": "cx"}}, codex("ABC-9 here too"))
        self.sync()
        old = "2020-01-01T10:00:00Z"
        idx = {"old": core.Entry(id="old", n_prompts=3, last_ts=old), "cx": core.Entry(id="cx", n_prompts=3, last_ts=old, agent="codex")}
        with mock.patch.object(board.agents, "live_sessions", return_value=[]), mock.patch.dict(base.INDEX.entries, idx, clear=True):
            rows = {x["sid"]: x for x in board.results(self.db, {"q": "ABC-9"}, True)["items"]}
            self.assertIs(rows["old"]["handover"], True)
            self.assertIs(rows["cx"]["handover"], False)
            base.INDEX.entries["old"] = core.Entry(id="old", n_prompts=3, last_ts=core.time.strftime("%Y-%m-%dT%H:%M:%SZ", core.time.gmtime()))
            self.assertIs({x["sid"]: x for x in board.results(self.db, {"q": "ABC-9"}, True)["items"]}["old"]["handover"], False)
