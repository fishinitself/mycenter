"""mycenter/rules: what blocks a merge, the attention rules.
Run: python3 -m unittest discover -s tests"""
import unittest

import home  # noqa: F401  (first: the test home, before mycenter reads it)


class MergeChecks(unittest.TestCase):
    """What blocks a merge comes from the platform: my PR's column, and review requests with enough approvals."""

    @staticmethod
    def pr(src="BB", can=False, blockers=(), reviewers=(), checks="none", role="author"):
        return {"src": src, "author": "dan", "checks": checks, "conflict": False, "threads": [], "tasks": 0, "draft": False,
                "decision": None, "role": role, "can_merge": can, "blockers": list(blockers),
                "reviewers": [{"login": l, "name": l, "state": st, "at_head": True} for l, st in reviewers]}

    def test_mine(self):
        from mycenter.rules import turn
        cat, rs = turn.my_pr(self.pr(blockers=[{"kind": "approvals", "text": "You still need 1 more approval"}], reviewers=[("ann", "none")]), "me")
        self.assertEqual(cat, "review")
        self.assertIn({"code": "merge_check", "text": "You still need 1 more approval"}, rs)
        cat, rs = turn.my_pr(self.pr(src="GH", blockers=[{"kind": "checks", "who": ["sonar"]}], reviewers=[("ann", "approved")], checks="failed"), "me")
        self.assertEqual((cat, rs[0]), ("me", {"code": "ci_failed", "who": ["sonar"]}))
        cat, rs = turn.my_pr(self.pr(src="GH", can=True, reviewers=[("ann", "approved")], checks="failed"), "me")
        self.assertEqual((cat, rs[0]), ("me", {"code": "ci_failed"}))  # rules.md PR-6: a red check not required for the merge
        cat, rs = turn.my_pr(self.pr(can=True, reviewers=[("ann", "approved")], checks="failed"), "me")
        self.assertEqual((cat, rs[0]), ("me", {"code": "ci_failed"}))  # Bitbucket: a failed build without a merge check
        cat, _ = turn.review(self.pr(role="reviewer", reviewers=[("me", "none")], checks="failed"), "me")
        self.assertEqual(cat, "me")  # a review request stays where the review puts it; the red check is the author's
        cat, _ = turn.my_pr(self.pr(blockers=[{"kind": "checks", "text": "builds"}], reviewers=[("ann", "approved")], checks="pending"), "me")
        self.assertEqual(cat, "checks")

    def test_my_part_then(self):
        """PR-10: my pull request that waits for me marks what comes after my part (the reviewers' approval, checks)."""
        from mycenter.rules import turn
        pr = self.pr(reviewers=[("ann", "none"), ("bob", "none")]) | {"threads": [{"who": "ann", "mine": False, "bot": False}] * 7}
        cat, rs = turn.my_pr(pr, "me")
        self.assertEqual((cat, [(r["code"], bool(r.get("then"))) for r in rs]), ("me", [("threads", False), ("waiting", True)]))
        cat, rs = turn.my_pr(self.pr(reviewers=[("ann", "none")]), "me")  # nothing of mine: it waits for them, no "then"
        self.assertNotEqual(cat, "me")
        self.assertFalse(any(r.get("then") for r in rs))

    def test_changes_at_head(self):  # PR-5: changes requested at the head wait for me; on an older commit they do not
        from mycenter.rules import turn
        cat, rs = turn.my_pr(self.pr(reviewers=[("ann", "changes")]), "me")
        self.assertEqual(cat, "me")
        self.assertIn({"code": "changes", "who": ["ann"]}, rs)
        old = self.pr(reviewers=[("ann", "changes")])
        old["reviewers"][0]["at_head"] = False
        self.assertNotIn("changes", [r["code"] for r in turn.my_pr(old, "me")[1]])

    def test_reviews(self):
        from mycenter.rules import turn
        cat, rs = turn.review(self.pr(role="reviewer", reviewers=[("ann", "approved"), ("me", "none")], blockers=[{"kind": "other", "text": "x"}]), "me")
        self.assertEqual(cat, "team")
        self.assertIn({"code": "enough_approvals", "who": ["ann"]}, rs)
        cat, _ = turn.review(self.pr(role="reviewer", reviewers=[("ann", "approved")], blockers=[{"kind": "approvals", "text": "1 more"}]), "me")
        self.assertEqual(cat, "me")
        cat, _ = turn.review(self.pr(role="reviewer", can=True, reviewers=[("me", "none")]), "me")
        self.assertEqual(cat, "me")  # nobody approved yet: no approval required is not enough

    def test_others_review(self):  # RAD-2: a review someone else is on, or asked of a team, is not mine to take
        import re
        from mycenter.rules import turn
        cat, rs = turn.review(self.pr(role="reviewer", reviewers=[("pavel", "changes"), ("bot", "changes"), ("me", "none")]), "me", [re.compile("bot")])
        self.assertEqual(cat, "me")  # it still waits for me: the Radar puts it in its tail
        self.assertIn({"code": "others_review", "who": ["pavel"], "states": [{"who": "pavel", "state": "changes"}]}, rs)
        _, rs = turn.review(self.pr(role="reviewer", reviewers=[("ann", "none")]), "me")
        self.assertIn({"code": "team_request"}, rs)  # I am not among the reviewers: a team is asked
        codes = lambda p: [r["code"] for r in turn.review(p, "me")[1]]
        self.assertNotIn("others_review", codes(self.pr(role="reviewer", reviewers=[("me", "none"), ("ann", "none")])))  # nobody looked: mine
        mine = self.pr(role="reviewer", reviewers=[("pavel", "changes"), ("me", "changes")])
        mine["reviewers"][1]["at_head"] = False
        self.assertNotIn("others_review", codes(mine))  # I am in it already: review again

    def test_a_reviewer_who_wrote_is_on_it(self):  # RAD-2: a comment or a review summary from another reviewer: theirs
        import re
        from mycenter.rules import turn
        p = self.pr(role="reviewer", reviewers=[("phil", "none"), ("me", "none"), ("ann", "none")])
        p["reviewers"][0]["name"] = "Phil"
        p["commented"] = ["phil", "dan", "me", "renovate-bot"]  # the author and I do not count, nor a bot
        _, rs = turn.review(p, "me", [re.compile("bot")])
        self.assertIn({"code": "others_review", "who": ["Phil"], "states": [{"who": "Phil", "state": "commented"}]}, rs)
        p["commented"] = ["dan", "me"]
        self.assertNotIn("others_review", [r["code"] for r in turn.review(p, "me")[1]])  # nobody else wrote: mine
        p["commented"], p["reviewers"][0]["state"] = ["phil"], "approved"  # approved and wrote: named once, as approved
        self.assertIn({"who": "Phil", "state": "approved"}, next(r for r in turn.review(p, "me")[1] if r["code"] == "others_review")["states"])
        self.assertEqual(len(next(r for r in turn.review(p, "me")[1] if r["code"] == "others_review")["states"]), 1)

    def test_who_wrote_in_a_pr(self):  # RAD-2: Bitbucket's activities: comments and their replies, by their authors
        from mycenter.sources import prs
        acts = [{"action": "COMMENTED", "comment": {"author": {"name": "phil"}, "comments": [{"author": {"name": "ann"}}]}},
                {"action": "APPROVED", "user": {"name": "bob"}}, {"action": "COMMENTED", "comment": {"author": {"name": "phil"}}}]
        self.assertEqual(prs._bb_commenters(acts), ["ann", "phil"])

    def test_review_again(self):  # RAD-2 review_again: after my changes requested the author pushed: it waits for me again
        from mycenter.rules import turn
        p = self.pr(role="reviewer", reviewers=[("ann", "approved"), ("me", "changes")], blockers=[{"kind": "other", "text": "x"}])
        self.assertEqual(turn.review(p, "me")[0], "waiting_author")  # my changes at the head: the author's turn
        p["reviewers"][1]["at_head"] = False
        cat, rs = turn.review(p, "me")
        self.assertEqual(cat, "me")  # though others' approvals are enough
        self.assertIn({"code": "you_changes_pushed"}, rs)


    def test_github_review_summaries(self):
        """PR-4 on GitHub: a summary in a review's text or a comment; the newest per reviewer; a bot's counts too."""
        from unittest import mock
        from mycenter.sources import prs
        from mycenter.rules import turn
        rl = {"summary_pattern": r"^\s*\*\*Recommendation:\s*(APPROVE|REQUEST CHANGES|COMMENT)", "summary_block": ["REQUEST CHANGES"]}

        def n(reviews=(), comments=()):
            node = lambda who, body, at, key: {"author": {"login": who, "__typename": "Bot" if who.endswith("bot") else "User"},
                                               "body": body, key: at}
            return {"reviews": {"nodes": [node(*r, "submittedAt") for r in reviews]},
                    "comments": {"nodes": [node(*c, "createdAt") for c in comments]}}
        block, ok = "**Recommendation: REQUEST CHANGES**", "**Recommendation: APPROVE**"
        t1, t2, t3 = "2026-11-27T10:00:00Z", "2026-11-27T11:00:00Z", "2026-11-27T12:00:00Z"
        tr, head = turn.Rules(), prs._ts("2026-11-27T09:00:00Z")
        with mock.patch.object(prs, "rules", lambda: rl):
            self.assertEqual(prs._gh_summaries(n(reviews=[("ai-bot", block, t1)]), "me", tr, head),
                             [{"who": "ai-bot", "mine": False, "bot": True, "summary": "REQUEST CHANGES"}])  # a bot's verdict counts
            self.assertEqual(prs._gh_summaries(n(reviews=[("ann", block, t1)], comments=[("ann", ok, t2)]), "me", tr, head), [])  # newest
            self.assertEqual(prs._gh_summaries(n(comments=[("ann", block, t1), ("me", "fixed", t2)]), "me", tr, head), [])  # replied
            self.assertEqual(prs._gh_summaries(n(reviews=[("ann", block, t1)]), "me", tr, prs._ts(t3)), [])  # a commit came after
            talk = prs._gh_conversation(n(comments=[("ann", block, t1)]), "me", tr)
        self.assertEqual(talk, [])  # a summary is not also an unanswered word

    def test_review_conversations(self):
        """PR-7: in a PR I review, a conversation I am in waits for me, even after I approved; others' talk does not."""
        from mycenter.sources import prs
        from mycenter.rules import turn

        def n(*words):
            return {"comments": {"nodes": [{"author": {"login": w, "__typename": "User"}, "body": b} for w, b in words]}}
        tr = turn.Rules()
        self.assertEqual(prs._gh_conversation(n(("ann", "why this loop?"), ("bob", "to retry")), "me", tr, reviewer=True), [])
        talk = prs._gh_conversation(n(("me", "why this loop?"), ("bob", "to retry, see the log")), "me", tr, reviewer=True)
        self.assertEqual(talk, [{"who": "bob", "mine": False, "bot": False}])
        self.assertEqual(len(prs._gh_conversation(n(("bob", "@me what do you think?")), "me", tr, reviewer=True)), 1)
        pr = {"reviewers": [{"login": "me", "name": "me", "state": "approved", "at_head": True}], "threads": talk,
              "checks": "success", "conflict": False, "author": "bob", "blockers": [], "can_merge": True}
        self.assertEqual(turn.review(pr, "me"), ("me", [{"code": "threads", "n": 1, "who": ["bob"]}]))
        self.assertEqual(turn.review(pr | {"threads": []}, "me")[0], "done")

    def test_github_conversation(self):
        """A comment in a GitHub PR's conversation (not on a line of code) waits for my answer like a thread."""
        from mycenter.sources import prs
        from mycenter.rules import turn

        def n(*words):
            return {"comments": {"nodes": [{"author": {"login": w, "__typename": "Bot" if w.endswith("bot") else "User"}, "body": b}
                                           for w, b in words]}}
        ack = turn.Rules(ack=[r"^thanks"])
        self.assertEqual(prs._gh_conversation(n(("me", "done"), ("mark", "This fixes the symptom?")), "me", ack),
                         [{"who": "mark", "mine": False, "bot": False}])
        self.assertEqual(prs._gh_conversation(n(("mark", "why?"), ("me", "because")), "me", ack), [])
        self.assertEqual(prs._gh_conversation(n(("mark", "why?"), ("sonarbot", "Quality Gate Passed")), "me", ack),
                         [{"who": "mark", "mine": False, "bot": False}])  # an app's report is not an answer and not a question
        self.assertEqual(prs._gh_conversation(n(("ci-runner", "report")), "me", turn.Rules(ack=[r"^thanks"], bots=["ci-"])), [])
        self.assertEqual(prs._gh_conversation(n(("me", "fixed"), ("mark", "thanks!")), "me", ack), [])
        cat, rs = turn.my_pr(self.pr(src="GH", can=False, reviewers=[("mark", "none")]) | {
            "threads": prs._gh_conversation(n(("mark", "root cause?")), "me", ack)}, "me")
        self.assertEqual(cat, "me")
        self.assertIn({"code": "threads", "n": 1, "who": ["mark"]}, rs)


class Attention(unittest.TestCase):
    """Attention rules: the first that matches decides; sources, conditions, ages; checks; preview."""

    def test_decide(self):
        import time as t
        from mycenter.rules import attention as a
        rs = a.compile_rules([
            {"source": "prs", "who": ["dependabot", "renovate"], "action": "hide"},
            {"source": "questions", "where": "^SD$", "older_than": 14, "action": "fyi"},
            {"key": "ABC-", "action": "me"},
            {"action": "hide"},                       # no conditions: skipped
            {"who": "x", "action": "nope"},           # no such action: skipped
        ])
        self.assertEqual(len(rs), 3)
        now = t.time()
        d = lambda src, **v: (a.decide(src, v, rs, now) or (None, {}))[1].get("action")
        self.assertEqual(d("prs", who="dependabot[bot]"), "hide")
        self.assertIsNone(d("issues", who="dependabot"))            # another source
        self.assertEqual(d("questions", where="SD", ts=now - 20 * 86400), "fyi")
        self.assertIsNone(d("questions", where="SD", ts=now - 2 * 86400))   # not old enough
        self.assertEqual(d("slack", key="ABC-12 thread"), "me")

    def test_validate(self):
        from mycenter.rules import attention as a
        probs = a.validate({"attention": {"rules": [
            {"source": "slak", "action": "hide"}, {"source": "slack", "state": "dm", "action": "me"},
            {"source": "slack", "state": "nope", "action": "me"}, {"state": "fyi", "action": "hide"},
            {"who": "a(", "action": "fyi", "extra": 1}, {"action": "hide"}]}})
        got = {(p["path"], p["problem"].split()[0]) for p in probs}
        self.assertIn(("attention.rules[0].source", "'slak'"), got)
        self.assertNotIn("attention.rules[1].state", {p["path"] for p in probs})
        self.assertIn(("attention.rules[2].state", "'nope'"), got)
        self.assertIn(("attention.rules[3].state", "'fyi'"), got)   # without a source only "me" is known
        self.assertIn(("attention.rules[4].who", "'a('"), got)
        self.assertIn(("attention.rules[4]", "unknown"), got)
        self.assertIn(("attention.rules[5]", "no"), got)

    def test_annotate_and_preview(self):  # CFG-10: what a change of the rules moves, before it is written
        from mycenter.rules import attention as a
        items = [{"id": 1, "who": "bot", "group": "me"}, {"id": 2, "who": "ann", "group": "me"}]
        a.register("test", lambda it: {"who": it["who"], "state": it["group"]})
        a.items_of("test", lambda: items)
        try:
            out = a.annotate("test", items, a.compile_rules([{"who": "bot", "action": "hide"}]))
            self.assertEqual([o["attn"] and o["attn"]["action"] for o in out], ["hide", None])
            self.assertNotIn("attn", items[0])  # copies
            ch = a.preview([{"source": "test", "who": "ann", "action": "fyi"}])["test"]
            self.assertEqual([(c["who"], c["to"]) for c in ch], [("ann", "fyi")])
        finally:
            a._views.pop("test", None); a._sources.pop("test", None)


if __name__ == "__main__":
    unittest.main()


class AnsweredAndApproved(unittest.TestCase):
    """PR-11 (#433): a thread whose last word is a reviewer's who approved at the head says so; can be merged."""

    def pr(self, reviewers, threads, can=True):
        return {"src": "BB", "author": "me", "checks": "passed", "conflict": False, "threads": threads, "tasks": 0, "draft": False,
                "decision": None, "role": "author", "can_merge": can, "blockers": [],
                "reviewers": [{"login": l, "name": n, "state": st, "at_head": h} for l, n, st, h in reviewers]}

    def test_answered_and_approved(self):
        from mycenter.rules import turn
        cat, rs = turn.my_pr(self.pr([("leo", "Leo", "approved", True), ("bot", "ai-reviewer", "approved", True)],
                                     [{"who": "leo", "mine": False, "bot": False}]), "me")
        self.assertEqual(cat, "me")
        self.assertEqual(rs[0], {"code": "replied_ok", "n": 1, "who": ["Leo"]})
        self.assertNotIn("threads", [r["code"] for r in rs])
        self.assertIn({"code": "approved", "who": ["Leo", "ai-reviewer"], "then": True}, rs)

    def test_not_approved_at_head_or_someone_else_is_a_thread(self):
        from mycenter.rules import turn
        for reviewers, threads in (([("leo", "Leo", "approved", False)], [{"who": "leo", "mine": False, "bot": False}]),
                                   ([("leo", "Leo", "none", True)], [{"who": "leo", "mine": False, "bot": False}]),
                                   ([("leo", "Leo", "approved", True)], [{"who": "leo", "mine": False, "bot": False},
                                                                               {"who": "phil", "mine": False, "bot": False}])):
            with self.subTest(reviewers=reviewers, n=len(threads)):
                _, rs = turn.my_pr(self.pr(reviewers, threads), "me")
                self.assertEqual(rs[0]["code"], "threads")
