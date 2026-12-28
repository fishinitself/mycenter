"""mycenter/sources: what feeds do alike, GitHub issues, Slack, Linear, the task picker, questions.
Run: python3 -m unittest discover -s tests"""
import unittest

import home  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.settings import i18n


class Feeds(unittest.TestCase):
    """What every feed does alike: the interval from its config section, "poll now", the registry the server uses."""

    def test_interval_and_refresh(self):
        from mycenter.sources import feed
        rl, hits = {}, []
        f = feed.Feed("t", poll=lambda: None, enabled=lambda: True, snapshot=lambda: {"ts": 5, "errors": ["x"]},
                      rules=lambda: rl, interval=120, minimum=30, on_refresh=lambda: hits.append(1))
        self.assertEqual(f.interval(), 120)
        rl["interval"] = 10
        self.assertEqual(f.interval(), 30)  # never under the minimum
        rl["interval"] = "soon"
        self.assertEqual(f.interval(), 120)  # a value that is not a number: the default
        f.refresh_soon()
        self.assertEqual((hits, f._wake.is_set()), ([1], True))

    def test_read_start_is_kept(self):  # RAD-19: a check waits for a read that began after it, failed or not
        import time
        from unittest import mock
        from mycenter.sources import feed

        class Stop(Exception):
            pass

        def stop(_):
            raise Stop

        for fail in (False, True):
            def poll():
                if fail:
                    raise RuntimeError("down")
            f = feed.Feed("t", poll=poll, enabled=lambda: True, snapshot=dict, rules=dict, interval=60)
            self.assertEqual(f.began, 0)
            f._wake.wait = stop  # type: ignore[method-assign]
            t0 = time.time()
            with self.assertRaises(Stop), mock.patch.object(feed.traceback, "print_exc"):
                f.loop()
            self.assertGreaterEqual(f.began, t0)

    def test_a_read_that_raises_fails(self):  # CFG-27 (#610): not healthy on the strength of the last clean snapshot
        from unittest import mock
        from mycenter.sources import feed

        class Stop(Exception):
            pass

        def stop(_):
            raise Stop

        def poll():
            raise RuntimeError("socket timed out")
        f = feed.Feed("crash", poll=poll, enabled=lambda: True, snapshot=lambda: {"ts": 1, "errors": []}, rules=dict, interval=60)
        f._wake.wait = stop  # type: ignore[method-assign]
        with self.assertRaises(Stop), mock.patch.object(feed.traceback, "print_exc"):
            f.loop()
        with mock.patch.object(feed, "_feeds", [f]):
            st = feed.status()["crash"]
        self.assertIsNotNone(f.failing)
        self.assertEqual(st["errors"], ["RuntimeError: socket timed out"])
        f.poll = lambda: None
        with self.assertRaises(Stop):
            f.loop()
        self.assertEqual((f.failing, f.crash), (None, None), "a clean read clears it")

    def test_status_says_fresh_since(self):  # CFG-22: whether a feed's last read began after a given time
        from unittest import mock
        from mycenter.sources import feed
        f = feed.Feed("t", poll=lambda: None, enabled=lambda: True, snapshot=lambda: {"ts": 9}, rules=dict, interval=60)
        f.began = 100.0
        with mock.patch.object(feed, "_feeds", [f]):
            self.assertNotIn("fresh", feed.status()["t"])
            self.assertEqual((feed.status(99)["t"]["fresh"], feed.status(101)["t"]["fresh"]), (True, False))

    def test_registry(self):
        from mycenter.sources import builds, feed, issues, linear, lists, mail, meetings, prs, questions, slack, teams  # noqa: F401 (registering)
        # every feed module imported, so the set does not depend on what other tests imported before;
        # Jira news asks lists whether it has become the "Jira" list
        want = {"prs", "mail", "calendar", "lists", "slack", "teams", "linear", "builds"}
        self.assertEqual({f.name for f in feed.feeds()}, want)
        self.assertEqual(set(feed.status()), want)

    def test_calendar_off_shows_nothing(self):  # switched off in the settings: its meetings go at once, not at the next poll
        from unittest import mock
        from mycenter.sources import meetings
        with meetings._lock:
            meetings._state["events"] = [{"subject": "standup"}]
        try:
            with mock.patch.object(meetings, "enabled", return_value=False):
                self.assertEqual((meetings.snapshot()["events"], meetings.snapshot()["enabled"]), ([], False))
            with mock.patch.object(meetings, "enabled", return_value=True):
                self.assertEqual(meetings.snapshot()["events"], [{"subject": "standup"}])
        finally:
            with meetings._lock:
                meetings._state["events"] = []


class Issues(unittest.TestCase):
    """GitHub issues: which wait for me, and the rest by how they involve me."""

    @staticmethod
    def issue(author="ann", assignees=(), comments=()):
        return {"author": {"login": author}, "assignees": {"nodes": [{"login": a} for a in assignees]},
                "comments": {"nodes": [{"author": {"login": w}, "body": b} for w, b in comments]}}

    def test_classify(self):
        import re as re_
        from mycenter.sources import issues, questions
        ask = [re_.compile(a, re_.I) for a in questions.DEFAULT_ASK]
        g = lambda **kw: issues.classify(self.issue(**kw), "me", ask)[0]
        self.assertEqual(g(comments=[("bob", "@me can you check this")]), "me")         # mentioned
        self.assertEqual(g(comments=[("bob", "@meow thanks")]), "involved")             # not me
        self.assertEqual(g(assignees=["me"], comments=[("bob", "could you look?")]), "me")  # mine, and it asks
        self.assertEqual(g(assignees=["me"], comments=[("bob", "done, merged")]), "assigned")
        self.assertEqual(g(assignees=["me"], comments=[("me", "@me note to self?")]), "assigned")  # my own last word
        self.assertEqual(g(author="me"), "mine")
        self.assertEqual(g(), "involved")
        self.assertEqual(g(author="me", comments=[("bob", "why does it fail?")]), "me")  # CONV-4: my issue, and it asks
        self.assertEqual(g(assignees=["me"], comments=[("bob", "@ann could you look?")]), "assigned")  # CONV-6: to someone else
        self.assertEqual(g(comments=[("me", "see the log"), ("bob", "where is it?")]), "me")  # CONV-4: I took part
        self.assertEqual(g(comments=[("bob", "@me deployed to test")]), "me")  # CONV-5: a mention waits without a question
        self.assertEqual(g(assignees=["me"], comments=[("bob", "Thanks!")]), "assigned")  # CONV-2: an ack


class Slack(unittest.TestCase):
    """Slack's markup, links and threads, without the network."""

    def test_text_and_links(self):
        from mycenter.sources import slack
        slack._users[("T1", "U2")] = "Ann"
        self.assertEqual(slack._plain("tok", "T1", "<@U2> see <https://x.io/a|the doc> in <#C1|dev> &amp; <https://y.io>"),
                         "@Ann see the doc in #dev & https://y.io")
        self.assertEqual(slack._link("https://w.slack.com/", "C1", "171.000200"), "https://w.slack.com/archives/C1/p171000200")
        self.assertIn("thread_ts=170.1", slack._link("https://w.slack.com", "C1", "171.2", "170.1"))
        self.assertEqual(slack._thread_of({"permalink": "https://w.slack.com/archives/C1/p1?thread_ts=170.1&cid=C1"}), "170.1")
        self.assertIsNone(slack._thread_of({"permalink": "https://w.slack.com/archives/C1/p1"}))


class Linear(unittest.TestCase):
    """Linear's markdown as plain text; the secret field is hidden from Claude."""

    def test_plain_and_secret(self):
        from mycenter.settings import confgate
        from mycenter.sources import linear
        self.assertEqual(linear._plain("**Dear** [doc](https://x.io) ![img](https://y.io/a.png) `code`?"), "Dear doc code?")
        self.assertEqual(confgate.redact({"linear": [{"api_key": "lin_api_secret"}]})["linear"][0]["api_key"], "***")
        self.assertEqual(confgate.redact({"linear": [{"api_key": "keychain:k"}]})["linear"][0]["api_key"], "keychain:k")


class FeedAsk(unittest.TestCase):
    """The line a Claude session gets about an item of a feed (W-3: the context is built from the source's facts)."""

    def test_prompt(self):
        it = {"key": "FIS-8", "title": "Fix «it»", "url": "https://x/FIS-8", "sub": "Ann: can you look?"}
        s = i18n.feed_ask("en", "linear", it)
        self.assertTrue(s.startswith('From Linear: FIS-8 "Fix "it"" (https://x/FIS-8). Ann: can you look? Work out'), s)
        self.assertIn("Ann: done.", i18n.feed_ask("en", "slack", {**it, "sub": "Ann: done"}))
        self.assertTrue(i18n.feed_ask("en", "lists", {**it, "src": "jira"}).startswith("From Jira: "))  # a list's item names its source


class TaskSources(unittest.TestCase):
    """Task picker groups across trackers: older Jira groups, what each tracker shows, checks."""

    def test_normalize_and_validate(self):
        from mycenter.sources import tasks
        old = tasks.normalize({"title": "Sprint {sprint}", "jira": "ows", "jql": "assignee = currentUser()", "board": 11})
        self.assertEqual((old["source"], old["show"], old["query"], old["board"]), ("jira", "sprint", "assignee = currentUser()", 11))
        self.assertEqual(tasks.normalize({"jql": "x"})["show"], "custom")
        probs = tasks.validate({"picker": [
            {"source": "github", "show": "sprint"}, {"source": "linear", "show": "custom"}, {"source": "jira", "show": "custom"},
            {"source": "linear", "show": "sprint"}, {"source": "trello", "show": "mine"}, {"source": "github", "show": "mine"}]})
        paths = [p["path"] for p in probs]
        self.assertIn("picker[0].project", paths)         # GitHub's sprint is a project's iteration: it needs the project
        self.assertIn("picker[1].show", paths)            # Linear has no query language
        self.assertIn("picker[2].query", paths)           # custom needs its query
        self.assertIn("picker[3]", paths)                 # a cycle needs a team
        self.assertIn("picker[4].source", paths)
        self.assertNotIn("picker[5]", " ".join(paths))
        self.assertEqual(tasks.objects.LinearIssues.STATE["started"], "indeterminate")

    def test_task_prompt(self):
        s = i18n.task_start("en", {"key": "FIS-8", "summary": "Fix «it»", "url": "https://x/FIS-8"})
        self.assertTrue(s.startswith('Take on the task FIS-8 "Fix "it"" (https://x/FIS-8).'), s)


class AskPatterns(unittest.TestCase):
    """What counts as a question comes from the Jira list (where an old "questions" section goes), for Slack, Linear and
    the GitHub list too; a bad pattern there is reported."""

    def test_from_the_jira_list(self):
        from unittest import mock
        from mycenter.settings import confgate
        from mycenter.sources import lists, questions
        own = {"lists": [{"title": "Jira", "preset": "jira", "match": {"jira": "x"}, "jira_rules": {"ask_patterns": [r"\bkapow\b"]}}]}
        with mock.patch.object(lists.cfgmod, "get", lambda: own):
            self.assertEqual(questions.ask_patterns(), [r"\bkapow\b"])
        with mock.patch.object(lists.cfgmod, "get", lambda: {"questions": {"ask_patterns": [r"\bzap\b"]}}):
            self.assertEqual(questions.ask_patterns(), [r"\bzap\b"])  # an old section, read as the Jira list
        with mock.patch.object(lists.cfgmod, "get", lambda: {}):
            self.assertEqual(questions.ask_patterns(), questions.DEFAULT_ASK)
        bad = {"lists": [{"title": "Jira", "preset": "jira", "jira_rules": {"ask_patterns": ["(unclosed"]}}]}
        self.assertIn("lists[0].jira_rules.ask_patterns[0]", [x["path"] for x in confgate.validate(bad)])


class GithubProjectTasks(unittest.TestCase):
    """Tasks from a GitHub project: its current iteration (like a Jira sprint) or a view; drafts left out; a task's
    category from the order of the Status options."""

    def got(self, group, **kw):
        from unittest import mock
        from mycenter.sources import ghprojects as g, tasks
        asked = {}

        def items(project, view=None, query=None, limit=50):
            asked.update(project=project, view=view, query=query)
            mk = lambda n, st, state="OPEN": {"id": f"I{n}", "type": "ISSUE", "status": st, "iteration": None, "content": {
                "number": n, "title": f"T{n}", "url": f"https://github.com/acme/app/issues/{n}", "state": state, "updatedAt": "2026-11-20T00:00:00Z",
                "repository": {"nameWithOwner": "acme/app", "name": "app"}}}
            return {"title": "Roadmap", "url": "u", "owner": "acme", "number": 7, "current": kw.get("current"),
                    "status": {"name": "Status", "options": ["Todo", "Doing", "Done"]},
                    "items": [mk(1, "Todo"), mk(2, "Doing"), mk(3, "Done"), mk(4, "Doing", "CLOSED"), mk(5, ""),
                              {"id": "D", "type": "DRAFT_ISSUE", "status": "Todo", "iteration": None, "content": {"title": "idea"}}]}
        with mock.patch.object(g, "items", items):
            return tasks._group(group), asked

    def test_iteration_group(self):
        r, asked = self.got({"source": "github", "show": "sprint", "project": "acme/7", "title": "Roadmap · {sprint}"}, current="S4")
        self.assertEqual(asked, {"project": "acme/7", "view": None, "query": "iteration:@current assignee:@me"})
        self.assertEqual(r["title"], "Roadmap · S4")
        self.assertEqual([i["category"] for i in r["issues"]], ["new", "indeterminate", "done", "done", "new"])  # no draft
        self.assertEqual(r["issues"][0]["repo"], "acme/app")

    def test_project_group_by_view_or_mine(self):
        _, asked = self.got({"source": "github", "show": "project", "project": "acme/7", "view": 3})
        self.assertEqual((asked["view"], asked["query"]), (3, ""))
        _, asked = self.got({"source": "github", "show": "project", "project": "acme/7"})
        self.assertEqual(asked["query"], "assignee:@me is:open")  # neither a view nor a filter: my open items
        _, asked = self.got({"source": "github", "show": "sprint", "project": "acme/7", "query": "status:Todo"})
        self.assertEqual(asked["query"], "iteration:@current status:Todo")

    def test_current_iteration(self):
        import datetime as d
        from mycenter.sources import ghprojects as g
        f = {"configuration": {"iterations": [{"title": "S1", "startDate": "2026-11-02", "duration": 14}, {"title": "S2", "startDate": "2026-11-16", "duration": 14}]}}
        self.assertEqual(g.current_iteration(f, d.date(2026, 11, 20)), "S2")
        self.assertEqual(g.current_iteration(f, d.date(2026, 11, 15)), "S1")
        self.assertIsNone(g.current_iteration(f, d.date(2026, 12, 31)))


if __name__ == "__main__":
    unittest.main()
