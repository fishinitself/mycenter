"""M-0d (#626, epic #627): an object's type comes from the model, from its source and address, never from its key."""
import unittest

import home  # noqa: F401  (the test home, before mycenter reads it)
from mycenter.sources import types


class Types(unittest.TestCase):
    def test_type_of_each_source(self):
        cases = [
            ({"src": "bitbucket", "key": "repo#12", "url": "https://bb.example/projects/P/repos/r/pull-requests/12"}, "pr"),
            ({"src": "gitlab", "key": "app!3", "url": "https://gl.example/g/app/-/merge_requests/3"}, "pr"),
            ({"src": "gitlab", "key": "app#4", "url": "https://gl.example/g/app/-/issues/4"}, "issue"),
            ({"src": "github", "key": "app#5", "url": "https://github.com/o/app/pull/5"}, "pr"),
            ({"src": "github", "key": "app#6", "url": "https://github.com/o/app/issues/6"}, "issue"),
            ({"src": "github", "id": "ghp:x", "key": "draft", "url": "https://github.com/orgs/o/projects/1"}, "item"),
            ({"src": "jira", "key": "ABC-1"}, "issue"), ({"src": "linear", "key": "LIN-2"}, "issue"),
            ({"src": "slack", "key": "#general"}, "chat"), ({"src": "teams", "key": "Ann"}, "chat"), ({"src": "", "key": "x"}, "item")]
        self.assertEqual([types.type_of(it) for it, _ in cases], [want for _, want in cases])

    def test_a_key_in_a_pr_title_is_a_relation(self):
        it = types.typed({"src": "bitbucket", "key": "gen#9", "title": "ABC-1900 Clean the work dir; see ABC-1900 and XY-2",
                          "url": "https://bb.example/projects/P/repos/gen/pull-requests/9"})
        self.assertEqual(it["type"], "pr")
        self.assertEqual(it["refs"], [{"type": "issue", "key": "ABC-1900"}, {"type": "issue", "key": "XY-2"}])
        self.assertEqual(types.typed({"src": "jira", "key": "ABC-1", "title": "Relates to ABC-2"})["refs"], [], "only a PR's title names tasks")
