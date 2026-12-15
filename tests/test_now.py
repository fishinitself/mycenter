"""CARD-4: the step a busy session runs is its tool and what the tool runs on: the index keeps a few words of the tool's
input (a command's first line, a file's name, a pattern, a link) while the tool runs, and drops them when it ends."""
import unittest

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.sessions import core


class ToolBrief(unittest.TestCase):
    def test_brief(self):
        self.assertEqual(core.tool_brief({"command": "git push origin x\necho done"}), "git push origin x")
        self.assertEqual(core.tool_brief({"file_path": "/a/b/board.js", "old_string": "x"}), "board.js")
        self.assertEqual(core.tool_brief({"pattern": "TODO", "path": "/a"}), "TODO")
        self.assertEqual(core.tool_brief({"url": "https://e.example.com/x"}), "https://e.example.com/x")
        self.assertEqual(len(core.tool_brief({"command": "x" * 500})), 140)
        self.assertIsNone(core.tool_brief({}))
        self.assertIsNone(core.tool_brief("not a dict"))

    def test_kept_while_it_runs(self):
        import re
        rx = type("Rx", (), {"keys": re.compile(r"\bABC-\d+\b"), "pr": None, "tc": None})()
        e = core.Entry(id="s")
        e.feed({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "make test"}}]}}, rx)
        self.assertEqual((e.pending_tool, e.pending_input), ("Bash", "make test"))
        e.feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": "ok"}]}}, rx)
        self.assertEqual((e.pending_tool, e.pending_input), (None, None))

    def test_shown_updates_are_words(self):  # CARD-4: an update shown in the terminal is the turn's words; a hidden thought is not
        import re
        rx = type("Rx", (), {"keys": re.compile(r"\bABC-\d+\b"), "pr": None, "tc": None})()
        e = core.Entry(id="s")
        e.feed({"type": "assistant", "timestamp": "2026-12-06T08:00:00Z", "message": {"content": [{"type": "text", "text": "Looking."}]}}, rx)
        e.feed({"type": "assistant", "timestamp": "2026-12-06T08:01:00Z", "thinkingDisplay": "updates",
                "message": {"content": [{"type": "thinking", "thinking": "", "signature": "x"}]}}, rx)
        self.assertEqual(e.last_text, "Looking.")
        e.feed({"type": "assistant", "timestamp": "2026-12-06T08:02:00Z", "thinkingDisplay": "updates",
                "message": {"content": [{"type": "thinking", "thinking": "Found it: the line shrinks.", "signature": "x"}]}}, rx)
        self.assertEqual((e.last_text, e.last_text_ts), ("Found it: the line shrinks.", "2026-12-06T08:02:00Z"))


class Turns(unittest.TestCase):
    """CARD-34: the dialogue's tail a card shows: my prompts and Claude's words, one item per turn, oldest first."""
    def test_tail(self):
        import re
        rx = type("Rx", (), {"keys": re.compile(r"\bABC-\d+\b"), "pr": None, "tc": None})()
        e = core.Entry(id="s")
        you = lambda txt, ts: e.feed({"type": "user", "timestamp": ts, "message": {"role": "user", "content": txt}}, rx)
        said = lambda txt, ts, **k: e.feed({"type": "assistant", "timestamp": ts, **k, "message": {"content": [{"type": "text", "text": txt}]}}, rx)
        you("Fix the card", "t1")
        said("Looking.", "t2")
        e.feed({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash", "input": {"command": "ls"}}]}}, rx)
        e.feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "x", "content": "a.py"}]}}, rx)  # no line of its own
        said("Done: the card is fixed.", "t3")  # the same turn: a line of its own (CARD-34: a live feed of the turn)
        said("A side note", "t3b", isSidechain=True)  # a subagent's: not the dialogue
        you("Thanks", "t4")
        self.assertEqual(e.turns, [{"who": "you", "text": "Fix the card", "ts": "t1"}, {"who": "claude", "text": "Looking.", "ts": "t2"},
                                   {"who": "claude", "text": "Done: the card is fixed.", "ts": "t3"}, {"who": "you", "text": "Thanks", "ts": "t4"}])
        for i in range(10):
            you(f"q{i}", f"q{i}")
            said("x" * 900, f"a{i}")
        self.assertEqual(len(e.turns), core.TURNS)  # only the tail
        self.assertEqual([x["who"] for x in e.turns[-2:]], ["you", "claude"])
        self.assertLess(len(e.turns[-1]["text"]), 700)  # each cut short
        self.assertEqual(core.Entry(**{k: v for k, v in e.to_dict().items()}).turns, e.turns)  # kept in the index
        you("Go on with the feed", "g0")
        for i in range(30):  # one long turn: every update stays a line, my words stay with them
            said(f"step {i}", f"s{i:02d}")
        self.assertEqual(len(e.turns), core.TURNS)
        self.assertEqual(e.turns[0], {"who": "you", "text": "Go on with the feed", "ts": "g0"})
        self.assertEqual([x["text"] for x in e.turns[1:]], [f"step {i}" for i in range(30 - core.TURNS + 1, 30)])


if __name__ == "__main__":
    unittest.main()
