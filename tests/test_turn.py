"""rules.md, Conversations: one module decides whether a conversation waits for me (CONV-1..CONV-3, gap G11).
A source gives the facts (who wrote what, bot or not, resolved or not); mycenter/rules/turn.py gives the verdict."""
import os, re, sys, tempfile, unittest

TMP = tempfile.mkdtemp()
os.environ.setdefault("MYCENTER_HOME", os.path.join(TMP, "data"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def msg(who, text="", mine=False, bot=False, when="2026-11-27T10:00:00Z"):
    return {"who": who, "text": text, "mine": mine, "bot": bot, "when": when}


class Conversations(unittest.TestCase):
    def setUp(self):
        from mycenter.rules import turn
        self.t = turn
        self.rules = turn.Rules()  # the defaults: no narrowing by ask_patterns, the default acks

    def waits(self, messages, resolved=False, rules=None):
        return self.t.waits({"messages": messages, "resolved": resolved}, rules or self.rules)

    def test_conv1_someone_elses_last_word_waits(self):
        r = self.waits([msg("me", "done", mine=True), msg("ann", "one more thing here")])
        self.assertEqual((r["who"], r["code"]), ("ann", "unanswered"))

    def test_the_same_inputs_give_the_same_turn(self):  # M-4: computed, not kept; nothing is changed on the way
        import copy
        conv = {"messages": [msg("me", "done", mine=True), msg("ann", "one more thing here")], "resolved": False}
        before = copy.deepcopy(conv)
        self.assertEqual(self.t.waits(conv, self.rules), self.t.waits(conv, self.rules))
        self.assertEqual(conv, before)

    def test_conv1_my_last_word_does_not_wait(self):
        self.assertIsNone(self.waits([msg("ann", "fix this"), msg("me", "fixed in abc", mine=True)]))

    def test_conv1_ask_patterns_narrow(self):
        rules = self.t.Rules(ask=[r"\?", r"can you"])
        self.assertIsNone(self.waits([msg("ann", "deployed to test")], rules=rules))
        self.assertEqual(self.waits([msg("ann", "can you check it")], rules=rules)["who"], "ann")

    def test_conv2_resolved_does_not_wait(self):
        self.assertIsNone(self.waits([msg("ann", "fix this")], resolved=True))

    def test_conv2_an_ack_closes_whoever_wrote_it(self):
        self.assertIsNone(self.waits([msg("me", "fixed", mine=True), msg("ann", "Thanks!")]))
        self.assertIsNone(self.waits([msg("ann", "fix this"), msg("bob", "ok")]))

    def test_conv2_default_acks(self):
        for word in ("thanks", "thank you", "ok", "LGTM", "done", "спасибо", "ок", "👍"):
            self.assertTrue(self.t.Rules().is_ack(word), word)
        for reply in ("Thanks!", "ok 👍", "LGTM, thanks", "👍", "Dear @alice, thank you!", "Dear [~alice], thank you for the detailed explanation.",
                      "Hi all, спасибо большое за помощь"):
            self.assertTrue(self.t.Rules().is_ack(reply), reply)
        for reply in ("ok, but why does it fail on Java 17?", "ок, а почему падает на Java 17?", "thanks, but please also fix the test",
                      "done?", "ok I will look at the rest tomorrow and then merge it",
                      "спасибо, а когда будет релиз?", "thank you, please also update the docs", "@alice let's post it on our blog too"):
            self.assertFalse(self.t.Rules().is_ack(reply), reply)  # a question, a request or more words is not an ack

    def test_conv2_thanks_with_a_request_to_someone_waits(self):
        """#840: a reply that starts with thanks and then asks someone by name keeps the request; thanks to someone
        named stays an ack; the user's own ack_patterns still decide."""
        r = self.t.Rules()
        for reply in ("Спасибо! @me проверь сборку до релиза", "Thanks! @me rerun CI before merging",
                      "Thank you [~alice], now [~bob] merge it"):
            self.assertFalse(r.is_ack(reply), reply)
        for reply in ("Thanks @bob!", "@bob thanks for the fix", "Thanks, @bob, thank you!", "Thanks for the review @alice @bob."):
            self.assertTrue(r.is_ack(reply), reply)
        self.assertTrue(self.t.Rules(ack=[r"^thanks"]).is_ack("Thanks! @me rerun CI before merging"), "the user's list")

    def test_conv3_a_bot_does_not_wait(self):
        self.assertIsNone(self.waits([msg("sonarcloud", "Quality gate passed", bot=True)]))

    def test_conv3_a_bot_does_not_hide_a_person(self):
        r = self.waits([msg("ann", "why this loop?"), msg("coderabbit", "Summary of changes", bot=True)])
        self.assertEqual(r["who"], "ann")

    def test_conv3_bots_by_pattern(self):
        rules = self.t.Rules(bots=[r"\bbot\b", r"jenkins"])
        self.assertIsNone(self.waits([msg("jenkins", "Build #5 failed")], rules=rules))

    def test_who_are_all_people_after_my_last_word(self):
        r = self.waits([msg("me", "pushed", mine=True), msg("ann", "looks odd"), msg("bob", "agree with ann")])
        self.assertEqual((r["who"], r["people"]), ("bob", ["ann", "bob"]))


class Issues(unittest.TestCase):
    """CONV-4..CONV-7: an issue's conversation, with the source's facts on whom it concerns and whom words mention."""

    def setUp(self):
        from mycenter.rules import turn
        self.t, self.rules = turn, turn.Rules(ask=[r"\?", r"can you"])

    def waits(self, *messages, **conv):
        return self.t.waits({"messages": list(messages), **conv}, self.rules)

    def test_conv4_not_mine_only_a_mention_waits(self):
        self.assertIsNone(self.waits(msg("ann", "can you check?"), concerns=False))
        self.assertIsNotNone(self.waits(dict(msg("ann", "@me fyi"), to_me=True), concerns=False))
        self.assertIsNotNone(self.waits(msg("ann", "can you check?")))  # concerns me: by CONV-1

    def test_conv5_a_mention_waits_without_a_question(self):
        self.assertIsNone(self.waits(msg("ann", "deployed to test")))
        self.assertIsNotNone(self.waits(dict(msg("ann", "@me deployed to test"), to_me=True)))

    def test_conv6_addressed_to_someone_else(self):
        self.assertIsNone(self.waits(dict(msg("ann", "@bob can you check?"), to_others=True)))

    def test_conv7_closed_issue(self):
        self.assertIsNone(self.waits(msg("ann", "can you check?"), closed=True))
        self.assertIsNotNone(self.waits(dict(msg("ann", "@me why was it closed?"), to_me=True), closed=True))


class ReviewedByMe(unittest.TestCase):
    """PR-7: in a pull request I review, only a conversation I am in, or one that mentions me, can wait for me."""

    def test_involves(self):
        from mycenter.rules import turn
        self.assertTrue(turn.involves({"messages": [msg("me", "why?", mine=True), msg("ann", "because")]}, "me"))
        self.assertTrue(turn.involves({"messages": [msg("ann", "@me can you look at this?")]}, "me"))
        self.assertFalse(turn.involves({"messages": [msg("ann", "fix it"), msg("bob", "done, @mel?")]}, "me"))  # @mel is not me
        self.assertFalse(turn.involves({"messages": [msg("ann", "write to me@example.com")]}, "me"))  # an address is no mention


class AskPatternsSetting(unittest.TestCase):
    """CONV-8: ask_patterns of a source or a list, else the Jira list's, else the defaults; [] switches them off."""

    def test_order(self):
        from unittest import mock
        from mycenter.sources import questions
        with mock.patch.object(questions, "jira_rules", lambda: {}):
            self.assertEqual(questions.ask_patterns(), questions.DEFAULT_ASK)
            self.assertEqual(questions.ask_patterns(None, ["x"]), ["x"])
            self.assertEqual(questions.ask_patterns(["mine"], ["x"]), ["mine"])
            self.assertEqual(questions.ask_patterns([]), [])
        with mock.patch.object(questions, "jira_rules", lambda: {"ask_patterns": ["jira"]}):
            self.assertEqual(questions.ask_patterns(), ["jira"])
            self.assertEqual(questions.ask_patterns(None), ["jira"])
            self.assertEqual(questions.ask_patterns([]), [])

    def test_off_means_every_word_waits(self):
        from mycenter.sources import slack
        slack._users[("T1", "U2")] = "Bob"
        conv = slack._conv("tok", "T1", "U1", [{"user": "U2", "text": "deployed to test", "ts": "1.0"}])
        self.assertEqual(slack._group(conv, "dm", []), "me")
        self.assertEqual(slack._group(conv, "dm", [re.compile(r"\?")]), "dm")

    def test_sources_and_lists_use_their_own(self):
        from unittest import mock
        from mycenter.sources import linear, lists, questions, slack
        seen = []
        with mock.patch.object(questions, "jira_rules", lambda: {}), \
                mock.patch.object(slack, "workspaces", lambda: [{"token": "t", "ask_patterns": ["s"]}]), \
                mock.patch.object(slack, "_poll_workspace", lambda w, wi, ask, now: seen.append([r.pattern for r in ask]) or []):
            slack.poll()
        with mock.patch.object(questions, "jira_rules", lambda: {}), \
                mock.patch.object(linear, "workspaces", lambda: [{"api_key": "k", "ask_patterns": []}]), \
                mock.patch.object(linear, "_poll_workspace", lambda w, wi, ask, now: seen.append([r.pattern for r in ask]) or []):
            linear.poll()
        from mycenter.sources import issues
        with mock.patch.object(questions, "jira_rules", lambda: {}), mock.patch.object(issues, "_login", lambda: "me"), \
                mock.patch.object(issues, "classify", lambda raw, me, ask: seen.append([r.pattern for r in ask]) or ("fyi", {})):
            lists._waits_github({"_raw": {}, "last": {}}, {"ask_patterns": ["g"]})
        self.assertEqual(seen, [["s"], [], ["g"]])

    def test_config_check(self):
        from mycenter.settings import confgate
        cfg = {"slack": [{"token": "t", "ask_patterns": ["("]}], "lists": [{"title": "A", "ask_patterns": ["["]}]}
        paths = {p["path"] for p in confgate.validate(cfg)}
        self.assertTrue({"slack[0].ask_patterns[0]", "lists[0].ask_patterns[0]"} <= paths, paths)


class PullRequestTurn(unittest.TestCase):
    """SRC-5: the verdict on a pull request is made in turn.py from the facts prs.py gathers."""

    def test_verdicts_live_in_turn(self):
        from mycenter.sources import prs
        from mycenter.rules import turn
        self.assertFalse(hasattr(prs, "classify_mine") or hasattr(prs, "classify_review"))
        pr = {"src": "BB", "reviewers": [{"login": "ann", "name": "Ann", "state": "approved", "at_head": True}],
              "can_merge": True, "blockers": [], "checks": "ok", "conflict": False, "threads": [], "tasks": 0,
              "draft": False, "decision": None, "author": "me"}
        self.assertEqual(turn.my_pr(pr, "me"), ("ready", [{"code": "approved", "who": ["Ann"]}]))
        self.assertEqual(turn.review(pr | {"author": "ci-bot"}, "me", [re.compile("bot")])[0], "team")
        self.assertEqual(turn.review(pr | {"reviewers": []}, "me", [re.compile("bot")])[0], "me")
        self.assertEqual(turn.review(pr | {"reviewers": [], "author": "ci-bot"}, "me", [re.compile("bot")])[0], "bot")

    def test_commented_is_not_unlooked(self):
        """PR-9: a review I only wrote in (a comment, a review "Comment", a line comment) says so, not "not looked"."""
        from mycenter.rules import turn
        pr = {"src": "GH", "reviewers": [{"login": "me", "name": "me", "state": "none", "at_head": False}], "can_merge": False,
              "blockers": [], "checks": "ok", "conflict": True, "threads": [], "tasks": 0, "draft": False, "decision": None, "author": "ann"}
        codes = lambda p: [r["code"] for r in turn.review(p, "me")[1]]
        self.assertEqual(codes(pr)[0], "not_looked")
        self.assertEqual(codes(pr | {"commented": ["me"]})[0], "you_commented")  # a review "Comment" or a line comment
        self.assertEqual(codes(pr | {"i_said": True})[0], "you_commented")       # a plain comment in the conversation
        self.assertEqual(codes(pr | {"commented": ["bob"]})[0], "not_looked")    # someone else's words are not mine
        self.assertEqual(turn.review(pr | {"i_said": True}, "me")[0], turn.review(pr, "me")[0])  # it still waits for my review
        # GitHub: a plain comment of mine in the conversation is "i_said"; another's is not
        from unittest import mock
        from mycenter.sources import prs
        def gh(who):
            n = {"comments": {"nodes": [{"author": {"login": who}, "body": "Merge main first, please", "createdAt": "2026-12-17T16:40:00Z"}]},
                 "commits": {"nodes": [{"commit": {"committedDate": "2026-12-17T10:00:00Z"}}]}, "repository": {"nameWithOwner": "o/r", "name": "r", "owner": {"login": "o"}},
                 "number": 541, "title": "t", "url": "u", "author": {"login": "ann"}}
            with mock.patch.object(prs.objects.pulls, "github", lambda q: [n]), mock.patch.object(prs, "_summary_rx", lambda: None):
                return prs._gh_collect("q", "reviewer", "me", turn.Rules(bots=[]))[0]["i_said"]
        self.assertEqual((gh("me"), gh("ann")), (True, False))


class RulesFromSettings(unittest.TestCase):
    def test_compiled_from_a_section(self):
        from mycenter.rules import turn
        r = turn.Rules.of({"ack_patterns": ["^merci$"], "ask_patterns": ["\\?"], "bot_patterns": ["bot"]})
        self.assertTrue(r.is_ack("merci") and not r.is_ack("thanks"))  # the user's own list replaces the defaults
        self.assertTrue(r.is_bot("renovate-bot") and r.asks("why?") and not r.asks("fyi"))
        d = turn.Rules.of({})
        self.assertTrue(d.is_ack("thanks") and d.asks("anything at all"))  # no ask_patterns: every word asks



class Carried(unittest.TestCase):
    """M-1: a live session carries an object it works on unless the object is only information."""
    def setUp(self):
        global turn
        from mycenter.rules import turn
    def test_information_stays_apart(self):
        for v in ("fyi", "robot", "noise"):
            self.assertFalse(turn.carried(v), v)

    def test_the_rest_is_carried(self):
        for v in ("waits", "work", "me", "cc", "assigned", "mine", "involved", None):
            self.assertTrue(turn.carried(v), v)

    def test_a_flag_carries_it(self):
        self.assertTrue(turn.carried("robot", flagged=True))


class CardOf(unittest.TestCase):
    """M-1 on the page: the live session whose card shows an object; the user's rule decides over the board."""
    def setUp(self):
        global turn
        from mycenter.rules import turn

    def item(self, attn=None, carry=True, live=True):
        return {"sessions": [{"sid": "s1", "live": live}, {"sid": "s2", "live": True}], "carry": carry,
                **({"attn": {"action": attn}} if attn else {})}

    def test_rule_over_carry(self):
        for attn, carry, want in [(None, True, "s1"), (None, False, None), ("me", False, "s1"), ("me", True, "s1"),
                                  ("fyi", True, None), ("hide", True, None), ("fyi", False, None)]:
            it = self.item(attn, carry)
            self.assertEqual(turn.card_of(it, turn.carries(it)), want, (attn, carry))

    def test_only_a_live_session(self):  # M-3: no live session, the object is placed by its own turn
        it = self.item(live=False)
        it["sessions"][1]["live"] = False
        self.assertIsNone(turn.card_of(it, turn.carries(it)))
        self.assertIsNone(turn.card_of({"carry": True}, True))  # no sessions
        it["sessions"][1]["live"] = True
        self.assertEqual(turn.card_of(it, turn.carries(it)), "s2")  # the first live one, wherever it stands

    def test_a_quiet_session_does_not_carry(self):  # M-11
        it = self.item()
        it["sessions"][0]["quiet"] = 4
        it["sessions"][1]["quiet"] = 5
        self.assertIsNone(turn.card_of(it, turn.carries(it)))
        self.assertIsNone(turn.card_of(it))  # a pull request neither

    def test_a_quiet_session_first_does_not_take_it_from_a_working_one(self):  # M-1, M-3 (#494)
        # best first puts a quiet live session started for the object (rank 3) before a working one named after it (2)
        it = self.item()
        it["sessions"][0]["quiet"] = 4
        self.assertEqual(turn.card_of(it, turn.carries(it)), "s2")
        self.assertEqual(turn.card_of(it), "s2")

    def test_a_pull_request_goes_with_any_rule(self):
        self.assertEqual(turn.card_of(self.item("hide", False)), "s1")  # PRs: carry=True, as the page did before


class NeedsMe(unittest.TestCase):
    """A tile on the page: the user's rule over the board's own decision (M-6: the user's rules have the last word)."""
    def setUp(self):
        global turn
        from mycenter.rules import turn

    def test_rule_over_the_board(self):
        for attn, board, want in [(None, True, True), (None, False, False), ("me", False, True), ("fyi", True, False),
                                  ("hide", True, False)]:
            it = {"attn": {"action": attn}} if attn else {}
            self.assertEqual(turn.needs_me(it, board), want, (attn, board))



class ForMe(unittest.TestCase):
    """The words since my last one that are for me ("for information" at least)."""
    def setUp(self):
        global turn
        from mycenter.rules import turn

    def test_after_my_last_word_only(self):
        said = [{"who": "a", "to_me": True}, {"who": "me", "mine": True}, {"who": "b"}, {"who": "bot", "bot": True},
                {"who": "c", "to_others": True}, {"who": "d", "to_me": True}]
        self.assertEqual([m["who"] for m in turn.for_me({"messages": said, "concerns": True})], ["b", "d"])

    def test_closed_or_not_mine_only_words_to_me(self):
        said = [{"who": "b"}, {"who": "d", "to_me": True}]
        self.assertEqual([m["who"] for m in turn.for_me({"messages": said, "closed": True})], ["d"])
        self.assertEqual([m["who"] for m in turn.for_me({"messages": said, "concerns": False})], ["d"])


if __name__ == "__main__":
    unittest.main()
