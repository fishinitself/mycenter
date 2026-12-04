"""CARD-12: any pull request can be split off into a new session, not only one the board's pull request list holds:
one it does not hold is looked up by its link."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.board import asks
from mycenter.settings import i18n


class PrByLink(unittest.TestCase):
    def test_github_and_bitbucket(self):
        one = {"title": "ABC-7 fix the login", "state": "MERGED", "branch": "feat/ABC-7-login", "author": "ann"}
        with mock.patch.object(asks.objects.pulls, "one", lambda u: one):
            gh = asks.pr_by_link("https://github.com/o/r/pull/12")
            bb = asks.pr_by_link("https://bb.example.com/projects/P/repos/R/pull-requests/7/overview")
        self.assertEqual({k: gh[k] for k in ("key", "src", "project", "repo", "id", "title", "branch")},
                         {"key": "gh:o/r#12", "src": "GH", "project": "o", "repo": "r", "id": 12, "title": "ABC-7 fix the login", "branch": "feat/ABC-7-login"})
        self.assertEqual((bb["key"], bb["src"], bb["project"], bb["repo"], bb["id"]), ("bb:P/R#7", "BB", "P", "R", 7))
        self.assertIsNone(asks.pr_by_link("https://elsewhere.example.com/x/1"))

    def test_a_lookup_that_fails_still_gives_a_pr(self):
        def down(u):
            raise OSError("down")
        with mock.patch.object(asks.objects.pulls, "one", down):
            p = asks.pr_by_link("https://github.com/o/r/pull/3")
        self.assertEqual((p["title"], p["branch"]), ("r#3", None))

    def test_a_session_for_a_pr_not_on_the_list(self):
        with mock.patch.object(asks.prs, "snapshot", lambda: {"mine": [], "reviews": []}), \
                mock.patch.object(asks, "pr_by_link", lambda u: None):
            with self.assertRaises(i18n.UserError):
                asks.pr_session({"url": "https://elsewhere.example.com/x/1"}, "en")
        seen = []
        pr = {"key": "gh:o/r#3", "src": "GH", "project": "o", "repo": "r", "id": 3, "url": "u", "title": "t", "keys": [], "role": "author", "branch": "b"}
        with mock.patch.object(asks.prs, "snapshot", lambda: {"mine": [], "reviews": []}), \
                mock.patch.object(asks, "pr_by_link", lambda u: seen.append(u) or pr), \
                mock.patch.object(asks.repos, "find_clone", lambda p: None), mock.patch.object(asks.repos, "clone_target", lambda p: "/x"):
            r = asks.pr_session({"url": "https://github.com/o/r/pull/3"}, "en")
        self.assertEqual((seen, r.get("no_clone")), (["https://github.com/o/r/pull/3"], True))  # then it asks where to clone, as for any PR


if __name__ == "__main__":
    unittest.main()
