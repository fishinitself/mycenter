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


if __name__ == "__main__":
    unittest.main()
