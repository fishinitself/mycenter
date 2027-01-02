"""PANE-9, PANE-10: what a search finds, and the archive that is read only when it is open. The page's copy of the rule is
checked on the same cases (find_cases.json) in browser_smoke.mjs."""
import json, os, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import base, views
from mycenter.rules import find
from mycenter.sessions import core

HERE = os.path.dirname(os.path.abspath(__file__))


class Find(unittest.TestCase):
    def test_cases(self):
        with open(os.path.join(HERE, "find_cases.json"), encoding="utf-8") as f:
            cases = json.load(f)
        for q, names, rest, want in cases:
            with self.subTest(q=q, names=names):
                self.assertEqual(find.hit(q, names, rest), want)


class Archive(unittest.TestCase):
    def ask(self, q, **kw):
        pr = "https://github.com/o/web/pull/12"
        def e(i, day, **k):
            return core.Entry(id=i, n_prompts=1, last_ts=f"2026-11-{day:02d}T10:00:00Z", **k)
        es = {"new": e("new", 20, title="later", keys=["ABC-12"]), "old": e("old", 10, title="first", keys=["ABC-1"]),
              "pr": e("pr", 5, title="the pull request", prs=[pr]), "tied": e("tied", 3, title="no key in its text")}
        counted = {}
        st = {"tasks": {"ABC-44": ["tied"]}}  # #842: linked by hand, named nowhere in its text
        with mock.patch.dict(base.INDEX.entries, es, clear=True), mock.patch.object(views.actions, "load_state", return_value=st), \
             mock.patch.object(views, "_prs_by_url", return_value={}):
            return [r["id"] for r in views.archive(q, set(), counted=counted, **kw)], counted["total"]

    def test_exact_first(self):
        self.assertEqual(self.ask(""), (["new", "old", "pr", "tied"], 4))
        self.assertEqual(self.ask("abc-44"), (["tied"], 1), "#842: a task linked by hand finds it")
        self.assertEqual(self.ask("abc-1"), (["old", "new"], 2))  # the older one is exactly it
        for q in ("web#12", "o/web#12", "https://github.com/o/web/pull/12/files"):
            self.assertEqual(self.ask(q), (["pr"], 1))
        self.assertEqual(self.ask("nothing such"), ([], 0))

    def test_count_only(self):
        with mock.patch.object(core.Entry, "to_dict", side_effect=AssertionError("a card built for a folded archive")):
            self.assertEqual(self.ask("", limit=0), ([], 4))
        self.assertEqual(self.ask("", limit=1, offset=1), (["old"], 4))


if __name__ == "__main__":
    unittest.main()
