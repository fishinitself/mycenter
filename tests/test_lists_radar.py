"""RAD-20 (#476): each list is drawn under the Radar with all it found. What has no news and no rule is quiet: in its
list only, never on the strip, in a card or asked of the model check. SRC-14: its pull requests are judged even with
no rules."""
import unittest
from unittest import mock

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import views
from mycenter.rules import attention
from mycenter.sources import lists, prs

PR = {"url": "https://bb.example/projects/PAY/repos/api/pull-requests/7", "role": "author", "category": "review", "author": "me",
      "reasons": [{"code": "waiting", "who": ["Leo", "Sam"]}]}


def found(n, src="bitbucket", url=None):
    return {"id": f"x:{n}", "url": url or f"https://bb.example/{n}", "src": src, "key": f"api#{n}", "title": f"T{n}",
            "where": "PAY/api", "status": "Open", "updated": "2026-12-20T10:00:00", "comments": 0}


def place(lst, trip):
    groups, labels, named = ["l0"], {"l0": lst["title"]}, {}
    return lists.arrange("l0", lst, trip, lists.compile_rules(lst.get("rules")), groups, labels, named), groups


class ListsUnderRadar(unittest.TestCase):
    def test_all_found_shown_quiet_in_its_own_pill(self):  # RAD-20
        lst = {"title": "Mine", "match": {"bitbucket": "role=AUTHOR"}}
        out, _ = place(lst, [(found(1), None, None), (found(2), {"kind": "comments", "when": "2026-12-21T10:00:00", "url": "u"}, None)])
        self.assertEqual([(x["key"], x["group"], bool(x.get("quiet"))) for x in out], [("api#1", "l0", True), ("api#2", "l0", False)])
        quiet = out[0]
        self.assertIsNone(quiet["event"], "no news: not marked as news")
        self.assertEqual(quiet["sub"], "Open")
        self.assertFalse(quiet["urgent"])

    def test_hidden_stays_hidden(self):  # RAD-20
        lst = {"title": "Mine", "match": {}, "rules": [{"key": "api#1", "to": "hide"}]}
        out, _ = place(lst, [(found(1), None, None), (found(2), None, None)])
        self.assertEqual([x["key"] for x in out], ["api#2"])

    def test_quiet_never_waits_whatever_a_rule_for_all_says(self):  # RAD-20
        lst = {"title": "Mine", "match": {}}
        out, _ = place(lst, [(found(1), None, None)])
        snap = {"items": out, "groups": ["l0"], "labels": {"l0": "Mine"}, "named": {}, "errors": [], "enabled": True, "ts": 1}
        me = lambda src, items, compiled=None: [{**it, "attn": {"action": "me"}, "sessions": [{"sid": "s1", "live": True}]} for it in items]
        with mock.patch.object(attention, "annotate", me), mock.patch.object(views, "lists_view", lambda s: s), \
                mock.patch.object(views.checks, "verdict") as asked:
            it = views.feed_out("lists", snap)["items"][0]
        self.assertEqual((it["needs_me"], it["card_of"], it["checked"]), (False, None, None))
        asked.assert_not_called()

    def test_not_fresh(self):  # RAD-20: a quiet item is not news, opened or not
        lst = {"title": "Mine", "match": {}}
        out, _ = place(lst, [(found(1), None, None)])
        with lists._lock:
            self.assertFalse(lists._marked(out[0])["fresh"])

    def test_a_pull_request_judged_with_no_rules(self):  # SRC-14
        lst = {"title": "Mine", "match": {"bitbucket": "role=AUTHOR"}}
        it = found(7, url=PR["url"])
        snap = {"mine": [PR], "reviews": [], "ts": 1}
        with mock.patch.object(prs, "snapshot", lambda: snap):
            vs = lists.waits(lst, [it, found(8, src="jira")])
        self.assertEqual(list(vs), ["x:7"], "only the pull request, from what the board read")
        self.assertEqual(vs["x:7"]["verdict"], "pr_review")
        out, _ = place(lst, [(it, None, vs["x:7"])])
        self.assertEqual((out[0]["pr"]["category"], out[0]["quiet"], out[0]["urgent"]), ("review", True, False))


if __name__ == "__main__":
    unittest.main()
