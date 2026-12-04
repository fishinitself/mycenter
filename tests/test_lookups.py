"""CARD-13: the pull requests and builds of a branch are looked up for every branch but master and main (develop too),
the same branches a card's tree leaves out."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.sessions import fit, links


class BranchLookups(unittest.TestCase):
    def looked(self, branch):
        seen = []
        repo = {"host": "gh", "owner": "o", "repo": "r"}
        with mock.patch.object(links, "repo_of", lambda cwd: repo), \
                mock.patch.object(links, "_prs", lambda r, b: seen.append(("pr", b)) or []), \
                mock.patch.object(links, "_tc", lambda b: seen.append(("tc", b)) or []):
            links._fetch(("/w", branch), "/w", branch)
        return seen

    def test_every_branch_but_the_default_ones(self):
        self.assertEqual(self.looked("develop"), [("pr", "develop"), ("tc", "develop")])
        self.assertEqual(self.looked("feat/ABC-1-x"), [("pr", "feat/ABC-1-x"), ("tc", "feat/ABC-1-x")])
        self.assertEqual(self.looked("main"), [])
        self.assertEqual(self.looked("master"), [])

    def test_the_tree_leaves_out_the_same(self):
        objs = [{"kind": "task", "ref": "ABC-1", "role": "own", "linked": True}]
        has_branch = lambda b: any(n["kind"] == "branch" for t in fit.tree(objs, b, {}, [])["roots"] for n in [t, *t["children"]])
        self.assertTrue(has_branch("develop"))
        self.assertFalse(has_branch("main"))


if __name__ == "__main__":
    unittest.main()
