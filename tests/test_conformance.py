"""rules.md, Conversations (CONV-1..CONV-8; ARCH-6: the verdict is made once, in rules/turn.py): the same scenarios for every source that decides "waits for me".

A scenario is a conversation written once, neutrally; each source has a small adapter that writes it in the source's
own format (its mentions, its bots, its closed state), runs the source's own code on it and says whether it waits.
A source whose module calls turn.waits must have an adapter here, or the guard test fails."""
import abc, os, re, sys, tempfile, unittest
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ.setdefault("MYCENTER_HOME", os.path.join(TMP, "data"))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.services import connections
from mycenter.sources import issues, linear, prs, questions, slack, teams
from mycenter.rules import turn  # noqa: E402

ASK = [re.compile(a, re.I) for a in questions.DEFAULT_ASK]
BOTS = [re.compile(b, re.I) for b in questions.DEFAULT_BOTS]

# (name, rule, words, context, waits). A word is (who, text); who is "me", "bob", "ann" or "bot"; "@me" and "@ann" in
# a text are mentions, which each adapter writes its own way. context: concerns (False: I am neither the assignee nor
# the author), closed. waits: with the ask patterns on; ANY: the same scenario when a source has them off (CONV-8).
SCENARIOS = [
    ("asks", "CONV-1", [("bob", "can you check the log?")], {}, True),
    ("I spoke last", "CONV-1", [("bob", "can you check?"), ("me", "done")], {}, False),
    ("news, no question", "CONV-8", [("bob", "deployed to test")], {}, False),
    ("an ack", "CONV-2", [("me", "fixed"), ("bob", "thanks!")], {}, False),
    ("thanks to me, long", "CONV-2", [("me", "fixed"), ("bob", "@me thanks a lot for the help")], {}, False),
    ("a bot alone", "CONV-3", [("bot", "Build failed?")], {}, False),
    ("a bot after a question", "CONV-3", [("bob", "can you check?"), ("bot", "linked a build")], {}, True),
    ("not mine, a question", "CONV-4", [("bob", "can you check?")], {"concerns": False}, False),
    ("not mine, I took part", "CONV-4", [("me", "see the log"), ("bob", "which one?")], {"concerns": False}, True),
    ("a mention, no question", "CONV-5", [("bob", "@me deployed to test")], {}, True),
    ("addressed to someone else", "CONV-6", [("me", "see the log"), ("bob", "@ann can you check?")], {}, False),
    ("closed, a question", "CONV-7", [("bob", "can you check?")], {"closed": True}, False),
    ("closed, a mention", "CONV-7", [("bob", "@me why was it closed?")], {"closed": True}, True),
]
ANY = {"news, no question": True}  # with the ask patterns off, a word that only tells something waits too


def code_files():
    """(name, path) of every module: server.py and the rest at the top, and mycenter/ with its subpackages."""
    out = [(f, os.path.join(ROOT, f)) for f in sorted(os.listdir(ROOT)) if f.endswith(".py")]
    for d, _, fs in sorted(os.walk(os.path.join(ROOT, "mycenter"))):
        out += [(f, os.path.join(d, f)) for f in sorted(fs) if f.endswith(".py")]
    assert len(out) > 30, out  # the scan sees the modules (it did not after they moved into subpackages)
    return out


class Adapter(abc.ABC):
    module = ""          # the module whose code decides
    rules = set()        # the rules that apply to this source; scenarios of other rules are skipped
    asks = True          # the ask patterns are on (CONV-8)

    @abc.abstractmethod
    def waits(self, words, ctx):
        """Whether the source's own code says this conversation waits for me."""


class GitHubIssue(Adapter):
    module, rules = "issues.py", {"CONV-1", "CONV-2", "CONV-3", "CONV-4", "CONV-5", "CONV-6", "CONV-7", "CONV-8"}

    def waits(self, words, ctx):
        issue = {"author": {"login": "ann"}, "assignees": {"nodes": [] if ctx.get("concerns") is False else [{"login": "me"}]},
                 "state": "CLOSED" if ctx.get("closed") else "OPEN",
                 "comments": {"nodes": [{"author": {"login": "ci", "__typename": "Bot"} if w == "bot" else {"login": w},
                                         "body": t, "createdAt": f"2026-11-2{i}T10:00:00Z"} for i, (w, t) in enumerate(words, 1)]}}
        return issues.classify(issue, "me", ASK)[0] == "me"


class JiraComment(Adapter):
    module, rules = "questions.py", GitHubIssue.rules

    def waits(self, words, ctx):
        return self.category(words, ctx) == "me"

    def category(self, words, ctx):
        c = [{"id": str(i), "author": {"name": "jira-bot" if w == "bot" else w, "displayName": w.title()},
              "body": re.sub(r"@(\w+)", r"[~\1]", t), "created": f"2026-11-2{i}T10:00:00.000+0000"} for i, (w, t) in enumerate(words, 1)]
        d = {"fields": {"comment": {"comments": c}}, "changelog": {"histories": []}}
        issue = {"key": "A-1", "fields": {"assignee": {"name": "ann" if ctx.get("concerns") is False else "me"}, "reporter": {"name": "bob"}}}
        with mock.patch.object(connections.jira, "get", lambda inst, path: d), mock.patch.object(connections.jira, "cloud", lambda inst: False):
            r = questions._evaluate({"url": "https://jira.example.com"}, issue, "me", {}, ASK, BOTS, done=bool(ctx.get("closed")))
        return r and r["category"]


class SlackThread(Adapter):
    module, rules = "slack.py", {"CONV-1", "CONV-2", "CONV-3", "CONV-5", "CONV-6", "CONV-8"}  # no issue: no CONV-4, CONV-7
    IDS = {"me": "U1", "bob": "U2", "ann": "U3", "bot": "B9"}

    def waits(self, words, ctx):
        for w, u in self.IDS.items():
            slack._users[("T1", u)] = w
        raw = [{"user": self.IDS[w], "text": re.sub(r"@(\w+)", lambda m: f"<@{self.IDS[m.group(1)]}>", t), "ts": f"170.{i}",
                **({"bot_id": "B1"} if w == "bot" else {})} for i, (w, t) in enumerate(words, 1)]
        return slack._group(slack._conv("tok", "T1", "U1", raw), "thread", ASK) == "me"


class TeamsChat(Adapter):
    """TEAMS-9: a chat, its messages in Graph's shape; whom a word mentions comes from its mentions by user id."""
    module, rules = "teams.py", SlackThread.rules
    IDS = {"me": "u-1", "bob": "u-2", "ann": "u-3"}

    def waits(self, words, ctx):
        msgs = []
        for i, (w, t) in enumerate(words, 1):
            names = re.findall(r"@(\w+)", t)
            body = re.sub(r"@(\w+)", lambda m: f'<at id="{names.index(m.group(1))}">{m.group(1)}</at>', t)
            frm = {"application": {"id": "a-9", "displayName": "Ci", "applicationIdentityType": "bot"}, "user": None} if w == "bot" \
                else {"application": None, "user": {"id": self.IDS[w], "displayName": w}}
            msgs.append({"id": str(i), "messageType": "message", "deletedDateTime": None, "createdDateTime": f"2026-12-2{i}T10:00:00Z",
                         "from": frm, "body": {"contentType": "html", "content": f"<p>{body}</p>"},
                         "mentions": [{"id": k, "mentionText": n, "mentioned": {"user": {"id": self.IDS[n], "displayName": n}}}
                                      for k, n in enumerate(names)]})
        return teams.group(teams.conversation(msgs, "u-1"), ASK) == "me"


class LinearComment(Adapter):
    module, rules = "linear.py", GitHubIssue.rules
    ME = {"id": "me", "displayName": "me"}

    def waits(self, words, ctx):
        nodes = [{"body": t, "createdAt": f"2026-11-2{i}T10:00:00Z", "user": None if w == "bot" else {"id": w, "name": w},
                  "botActor": {"name": "GitHub"} if w == "bot" else None} for i, (w, t) in enumerate(words, 1)]
        n = {"type": "issueNewComment", "comment": nodes[-1],
             "issue": {"state": {"type": "completed" if ctx.get("closed") else "started"}, "creator": {"id": "u9"},
                       "assignee": {"id": "ann" if ctx.get("concerns") is False else "me"}, "comments": {"nodes": nodes}}}
        return linear._group(n, self.ME, ASK) == "me"


class PrThread(Adapter):
    """A pull request's thread (Bitbucket) or its conversation (GitHub): CONV-1..CONV-3 (as PR-1, PR-2, PR-3), ask patterns
    off (CONV-8)."""
    module, rules, asks = "prs.py", {"CONV-1", "CONV-2", "CONV-3", "CONV-5", "CONV-8"}, False

    def __init__(self, src):
        self.src = src

    def waits(self, words, ctx):
        tr = turn.Rules(bots=[r"\bbot\b"])
        who = lambda w: "ci-bot" if w == "bot" else w
        if self.src == "GL":  # a discussion on a line, and the comments that start none: the same answer
            notes = [{"author": {"username": who(w)}, "body": t, "created_at": f"2026-12-03T08:00:{i:02d}Z", "system": False,
                      "resolvable": True, "resolved": False} for i, (w, t) in enumerate(words)]
            with mock.patch.object(prs, "rules", lambda: {}):
                thread = bool(prs._gl_threads([{"individual_note": False, "notes": notes}], "me", tr))
                talk = bool(prs._gl_threads([{"individual_note": True, "notes": [n]} for n in notes], "me", tr))
            assert thread == talk, (words, thread, talk)
            return thread
        if self.src == "GH":
            nodes = [{"author": {"login": who(w)}, "body": t} for w, t in words]
            with mock.patch.object(prs, "_summary_rx", lambda: None):
                return bool(prs._gh_conversation({"comments": {"nodes": nodes}}, "me", tr))
        root = {"id": 1, "author": {"name": who(words[0][0])}, "text": words[0][1], "createdDate": 1,
                "comments": [{"author": {"name": who(w)}, "text": t, "createdDate": i} for i, (w, t) in enumerate(words[1:], 2)]}
        acts = [{"action": "COMMENTED", "commentAction": "ADDED", "comment": root}]
        p = {"id": 1, "toRef": {"repository": {"slug": "r", "project": {"key": "P"}}}}
        with mock.patch.object(connections.bitbucket, "paged", lambda path, cap=500: acts), mock.patch.object(prs, "rules", lambda: {}):
            return bool(prs._bb_threads(p, "me", tr))


ADAPTERS = {"GitHub issue": GitHubIssue(), "Jira comment": JiraComment(), "Slack": SlackThread(), "Teams": TeamsChat(), "Linear": LinearComment(),
            "Bitbucket PR": PrThread("BB"), "GitHub PR": PrThread("GH"),
            "GitLab MR": PrThread("GL")}


class Conformance(unittest.TestCase):
    def test_every_source_every_scenario(self):
        for src, a in ADAPTERS.items():
            for name, rule, words, ctx, want in SCENARIOS:
                if rule not in a.rules:
                    continue
                with self.subTest(source=src, scenario=name, rule=rule):
                    self.assertEqual(a.waits(words, ctx), want if a.asks else ANY.get(name, want))

    def test_every_deciding_module_has_an_adapter(self):  # a new source with conversations joins these scenarios
        mods = {f for f, path in code_files() if f != "turn.py" and "turn.waits(" in open(path, encoding="utf-8").read()}
        self.assertEqual(mods, {a.module for a in ADAPTERS.values()})

    def test_every_rule_has_a_scenario(self):
        self.assertEqual({r for _, r, *_ in SCENARIOS}, {f"CONV-{i}" for i in range(1, 9)})


class AnsweredByMyReview(unittest.TestCase):
    """PR-7: in a pull request I review, my approval (or changes asked) given after a conversation's last word answers it;
    a word after my review waits for me again."""
    TR = turn.Rules(bots=[r"\bbot\b"])

    def gh(self, reply_at, review_at):
        iso = lambda h: f"2026-12-03T{h:02d}:00:00Z"
        nodes = [{"author": {"login": "me"}, "body": "Why not UTF-8?", "createdAt": iso(8)},
                 {"author": {"login": "ann"}, "body": "Declined by design.", "createdAt": iso(reply_at)}]
        n = {"reviewThreads": {"nodes": [{"isResolved": False, "comments": {"nodes": nodes}}]},
             "latestOpinionatedReviews": {"nodes": [{"author": {"login": "me"}, "state": "APPROVED", "submittedAt": iso(review_at)}]},
             "commits": {"nodes": [{"commit": {"committedDate": iso(7)}}]}, "repository": {"nameWithOwner": "o/r", "name": "r", "owner": {"login": "o"}},
             "number": 1, "title": "t", "url": "u", "author": {"login": "ann"}}
        with mock.patch.object(prs.objects.pulls, "github", lambda q: [n]), mock.patch.object(prs, "_summary_rx", lambda: None):
            return prs._gh_collect("q", "reviewer", "me", self.TR)[0]["threads"]

    def test_github(self):
        self.assertEqual(self.gh(reply_at=9, review_at=10), [])  # approved after her answer: answered
        self.assertEqual(len(self.gh(reply_at=11, review_at=10)), 1)  # she wrote after my approval: waits

    def bb(self, reply_at, review_at):
        root = {"id": 1, "author": {"name": "me"}, "text": "Why not UTF-8?", "createdDate": 1000,
                "comments": [{"author": {"name": "ann"}, "text": "Declined by design.", "createdDate": reply_at * 1000}]}
        acts = [{"action": "COMMENTED", "commentAction": "ADDED", "comment": root},
                {"action": "APPROVED", "user": {"name": "me"}, "createdDate": review_at * 1000}]
        p = {"id": 1, "toRef": {"repository": {"slug": "r", "project": {"key": "P"}}}}
        with mock.patch.object(connections.bitbucket, "paged", lambda path, cap=500: acts), mock.patch.object(prs, "rules", lambda: {}):
            return prs._bb_threads(p, "me", self.TR, reviewer=True)

    def test_bitbucket(self):
        self.assertEqual(self.bb(reply_at=2, review_at=3), [])
        self.assertEqual(len(self.bb(reply_at=4, review_at=3)), 1)


class AnsweredByMyReviewGitLab(unittest.TestCase):
    """PR-7 on GitLab: my verdict is a note of the merge request ("approved this merge request")."""

    def gl(self, reply_at, review_at):
        iso = lambda h: f"2026-12-03T{h:02d}:00:00Z"
        d = [{"individual_note": False, "notes": [
            {"author": {"username": "me"}, "body": "Why not UTF-8?", "created_at": iso(8), "system": False, "resolvable": True},
            {"author": {"username": "ann"}, "body": "Declined by design.", "created_at": iso(reply_at), "system": False, "resolvable": True}]},
             {"individual_note": True, "notes": [{"author": {"username": "me"}, "body": "approved this merge request",
                                                  "created_at": iso(review_at), "system": True}]}]
        verdicts, head_at = prs._gl_verdicts(d)
        with mock.patch.object(prs, "rules", lambda: {}):
            return prs._gl_threads(d, "me", AnsweredByMyReview.TR, reviewer=True, reviewed_at=verdicts["me"][1], head_at=head_at)

    def test_gitlab(self):
        self.assertEqual(self.gl(reply_at=9, review_at=10), [])
        self.assertEqual(len(self.gl(reply_at=11, review_at=10)), 1)


class CameToMe(unittest.TestCase):
    """RAD-2 task_new: an issue assigned to me by someone else waits; "only came to me" while no word of it waits."""

    def evaluate(self, words):
        c = [{"id": str(i), "author": {"name": w, "displayName": w.title()}, "body": t, "created": f"2026-11-2{i}T10:00:00.000+0000"}
             for i, (w, t) in enumerate(words, 1)]
        d = {"fields": {"comment": {"comments": c}}, "changelog": {"histories": [
            {"author": {"name": "bob"}, "created": "2026-11-20T09:00:00.000+0000", "items": [{"field": "assignee", "to": "me"}]}]}}
        issue = {"key": "A-1", "fields": {"assignee": {"name": "me"}, "reporter": {"name": "bob"}}}
        with mock.patch.object(connections.jira, "get", lambda inst, path: d), mock.patch.object(connections.jira, "cloud", lambda inst: False), \
                mock.patch.object(connections.jira, "user_id", lambda a: (a or {}).get("name") if isinstance(a, dict) else a):
            return questions._evaluate({"url": "https://jira.example.com"}, issue, "me", {}, ASK, BOTS)

    def test_assigned(self):
        r = self.evaluate([])
        self.assertEqual((r["category"], r["assigned_only"]), ("me", True))
        r = self.evaluate([("ann", "[~me] can you look at it?")])
        self.assertEqual((r["category"], r["assigned_only"]), ("me", False))


class NotWaiting(unittest.TestCase):
    """Where a conversation that does not wait goes, by each source's own groups."""

    def test_groups(self):
        slack._users[("T1", "U2")] = "bob"
        news = [{"user": "U2", "text": "deployed to test", "ts": "170.1"}]
        self.assertEqual(slack._group(slack._conv("tok", "T1", "U1", news), "thread", ASK), "thread")  # someone's news
        self.assertIsNone(slack._group(slack._conv("tok", "T1", "U1", news + [{"user": "U1", "text": "ok", "ts": "170.2"}]), "thread", ASK))
        n = {"type": "issueNewComment", "comment": {}, "issue": {"state": {"type": "started"}, "assignee": {"id": "me"}, "comments": {"nodes": []}}}
        self.assertEqual(linear._group(n, LinearComment.ME, ASK), "inbox")
        self.assertEqual(linear._group(n | {"type": "issueAssignedToYou"}, LinearComment.ME, ASK), "me")  # about me as such
        self.assertEqual(JiraComment().category([("bob", "deployed to test")], {}), "fyi")  # concerns me, only tells
        self.assertIsNone(JiraComment().category([("bob", "can you check?")], {"concerns": False}))  # not mine at all

        self.assertEqual(issues.classify({"author": {"login": "ann"}, "assignees": {"nodes": [{"login": "me"}]},
                                      "comments": {"nodes": [{"author": {"login": "bob"}, "body": "done"}]}}, "me", ASK)[0], "assigned")


if __name__ == "__main__":
    unittest.main()


class BitbucketNews(unittest.TestCase):
    """PR-8: a Bitbucket PR's news is the newest thing someone else did in it (its own update time moves only with
    pushes); its activity is read again at least every five minutes even when nothing in the PR list changed."""
    def setUp(self):
        prs._bb_detail.clear()

    def pr(self):
        repo = {"slug": "r", "project": {"key": "P"}}
        return {"id": 852, "toRef": {"repository": repo}, "fromRef": {"displayId": "b", "latestCommit": "abc"}, "title": "T",
                "updatedDate": 1_000_000, "createdDate": 1, "author": {"user": {"name": "me"}},
                "reviewers": [{"user": {"name": "rev"}, "status": "NEEDS_WORK"}], "properties": {}}

    def collect(self, acts, now):
        calls = []
        def paged(path, cap=500):
            calls.append(path)
            return acts
        with mock.patch.object(prs.objects.pulls, "bitbucket", lambda role: [self.pr()]), \
                mock.patch.object(connections.bitbucket, "paged", paged), \
                mock.patch.object(connections.bitbucket, "conf", lambda: {"url": "https://bb.example.com"}), \
                mock.patch.object(prs, "_bb_checks", lambda sha: "none"), mock.patch.object(prs, "_bb_merge", lambda pr: (True, [])), \
                mock.patch.object(prs, "rules", lambda: {}), mock.patch.object(prs.time, "time", lambda: now):
            return prs._bb_collect("AUTHOR", "me", prs.turn.Rules()), calls

    def test_news_is_others_activity(self):
        mine = {"action": "RESCOPED", "createdDate": 1_000_000, "user": {"name": "me"}}
        review = {"action": "REVIEWED", "createdDate": 5_000_000, "user": {"name": "rev"}}
        reply = {"action": "COMMENTED", "commentAction": "ADDED", "createdDate": 2_000_000, "user": {"name": "me"},
                 "comment": {"id": 1, "author": {"name": "me"}, "createdDate": 2_000_000, "text": "done",
                             "comments": [{"id": 2, "author": {"name": "rev"}, "createdDate": 7_000_000, "text": "not quite"}]}}
        got, _ = self.collect([mine, review, reply], 10_000)
        self.assertEqual(got[0]["updated"], 7_000)  # the reviewer's reply, not the push (updatedDate 1 000 s)
        got, _ = self.collect([mine], 10_100)
        self.assertEqual(got[0]["updated"], 7_000, "within five minutes the cached reading stands")

    def test_read_again_after_five_minutes(self):
        first = [{"action": "REVIEWED", "createdDate": 2_000_000, "user": {"name": "rev"}}]
        _, calls = self.collect(first, 10_000)
        self.assertEqual(len(calls), 1)
        later = first + [{"action": "REVIEWED", "createdDate": 9_000_000, "user": {"name": "rev"}}]  # same verdict, same fingerprint
        got, calls = self.collect(later, 10_000 + 60)
        self.assertEqual((calls, got[0]["updated"]), ([], 2_000))
        got, calls = self.collect(later, 10_000 + prs.BB_REREAD + 1)
        self.assertEqual((len(calls), got[0]["updated"]), (1, 9_000))


class BitbucketConflict(unittest.TestCase):
    """PR-1, the platform decides: Bitbucket 8.19's dashboard says nothing of a conflict (no mergeResult); its /merge
    does ("conflicted"), and the pull request then waits for me (recorded: tests/recorded/bitbucket)."""

    def test_a_conflict_comes_from_the_merge_read(self):
        pr = {"key": "bb:P/r#1", "project": "P", "repo": "r", "id": 1, "updated": 1, "head": "a", "checks": "none", "reviewers": []}
        m = {"canMerge": False, "conflicted": True, "outcome": "CONFLICTED", "vetoes": []}
        prs._merge_cache.clear()
        with mock.patch.object(connections.bitbucket, "get", lambda path, timeout=30, conf=None: m):
            can, blockers = prs._bb_merge(pr)
        self.assertEqual((can, blockers), (False, [{"kind": "conflict"}]))
        full = dict(pr, src="BB", draft=False, conflict=False, tasks=0, threads=[], title="", branch="b", author="me",
                    can_merge=can, blockers=blockers, decision=None)
        self.assertIn("conflict", [r["code"] for r in turn.my_pr(full, "me")[1]])
