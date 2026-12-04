"""M-1: a session works on an issue it created or changed in its tracker (a write: create, edit, comment, transition),
read from its transcript; a read does not count. The board then shows the issue as the session's own."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.sessions import core, fit


class IssueWrites(unittest.TestCase):
    def test_curl(self):
        w = lambda c: core.issue_writes("Bash", {"command": c})
        J = "https://jira.example.com/rest/api/2/issue"
        self.assertEqual(w(f'curl -s -u "$U:$P" -X PUT {J}/ABC-1 -d @f.json'), (["ABC-1"], False))
        self.assertEqual(w(f'curl -s -X POST {J}/ABC-2/comment -H "Content-Type: application/json" -d \'{{"body": "x"}}\''), (["ABC-2"], False))
        self.assertEqual(w(f'curl -s {J}/ABC-3/transitions -d \'{{"transition": {{"id": "1"}}}}\''), (["ABC-3"], False))  # -d is a POST
        self.assertEqual(w(f'curl -s -X POST {J} -d @new.json | python3 -c "..."'), ([], True))  # a create: the key comes back
        self.assertEqual(w(f'curl -s "{J}/ABC-4?fields=summary,status"'), ([], False))  # a read
        self.assertEqual(w(f'curl -s "{J}/ABC-5?fields=summary"; curl -s -X PUT {J}/ABC-6 -d @x'), (["ABC-6"], False))  # each curl apart
        self.assertEqual(w('echo "-X PUT /rest/api/2/issue/ABC-7"'), ([], False))  # not a curl
        self.assertEqual(core.issue_writes("Read", {"file_path": "/rest/api/2/issue/ABC-8"}), ([], False))

    def test_mcp_tools(self):
        self.assertEqual(core.issue_writes("mcp__claude_ai_Atlassian__editJiraIssue", {"issueIdOrKey": "ABC-1"}), (["ABC-1"], False))
        self.assertEqual(core.issue_writes("mcp__claude_ai_Atlassian__addCommentToJiraIssue", {"issueIdOrKey": "ABC-2"}), (["ABC-2"], False))
        self.assertEqual(core.issue_writes("mcp__claude_ai_Atlassian__createJiraIssue", {"projectKey": "ABC"}), ([], True))
        self.assertEqual(core.issue_writes("mcp__claude_ai_Atlassian__getJiraIssue", {"issueIdOrKey": "ABC-3"}), ([], False))

    def test_transcript(self):
        """The created issue's key comes from the call's result; the session's text names it too."""
        rx = mock.Mock(keys=__import__("re").compile(r"\bABC-\d+\b"), pr=None, tc=None)
        e0 = core.Entry(id="t")
        e0.feed({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash",
                 "input": {"command": "curl -s -X PUT https://j.example.com/rest/api/2/issue/XYZ-1 -d @x"}}]}}, rx)
        self.assertEqual(e0.wrote, [])  # not a key of a tracker the board knows
        e = core.Entry(id="s")
        use = lambda i, c: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": c}}]}}
        res = lambda i, out, err=False: {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": out, "is_error": err}]}}
        e.feed(use("t1", "curl -s -X POST https://j.example.com/rest/api/2/issue -d @new.json"), rx)
        e.feed(res("t1", '{"id":"10001","key":"ABC-9","self":"https://j.example.com/rest/api/2/issue/10001"}'), rx)
        e.feed(use("t2", "curl -s -X POST https://j.example.com/rest/api/2/issue -d @bad.json"), rx)
        e.feed(res("t2", '{"errorMessages":["ABC-77 is no project"]}', True), rx)  # a failed create names no issue of its own
        e.feed(use("t5", "curl -s -X POST https://j.example.com/rest/api/2/issue -d @bad2.json"), rx)
        e.feed(res("t5", '{"errorMessages":[],"errors":{"parent":"ABC-78 is not a valid parent for this issue type"}}'), rx)  # curl said ok
        e.feed(use("t6", "curl -s -X POST https://j.example.com/rest/api/2/issue -d @n.json | python3 -c 'print(key)'"), rx)
        e.feed(res("t6", "ABC-10\n"), rx)
        e.feed(use("t3", "curl -s -X PUT https://j.example.com/rest/api/2/issue/ABC-5 -d @x"), rx)
        e.feed(use("t4", "curl -s https://j.example.com/rest/api/2/issue/ABC-6"), rx)
        self.assertEqual(e.wrote, ["ABC-5", "ABC-10", "ABC-9"])
        self.assertIn("ABC-9", e.keys)
        self.assertEqual(core.Entry(**e.to_dict()).wrote, ["ABC-5", "ABC-10", "ABC-9"])  # kept in the index

    def test_own(self):
        """The written issue is the session's own on its card; another live session that wrote it has it."""
        names = fit.named("CRS build failure", None, "feat/x", "https://tc.example.com/build/1", ["ABC-1"])
        r = {o["ref"]: o["role"] for o in fit.roles("me", ["ABC-2", "ABC-1"], [], [], {}, [], [], {}, names)}
        self.assertEqual(r, {"ABC-2": "mention", "ABC-1": "own"})
        live = [{"entry": {"id": "me", "wrote": []}}, {"entry": {"id": "other", "wrote": ["ABC-1"], "title": "Other"}, "name": "Other"}]
        own = fit.own_sessions("me", ["ABC-1", "ABC-2"], {}, live, mock.Mock(entries={}))
        self.assertEqual(own, {"ABC-1": {"sid": "other", "live": True, "name": "Other"}})


if __name__ == "__main__":
    unittest.main()
