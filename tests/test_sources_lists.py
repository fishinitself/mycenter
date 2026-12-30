"""mycenter/sources: lists, the criteria the sources offer for them, GitHub Projects.
Run: python3 -m unittest discover -s tests"""
import datetime as dt, json, os, subprocess, tempfile, time, unittest, urllib.error, urllib.request

from home import TMP  # first: the test home, before mycenter reads it
from mycenter.sessions import actions
from mycenter.services import connections


class Lists(unittest.TestCase):
    """Lists: a query per source, and what counts as news about what it finds."""

    @staticmethod
    def found(id_, status="Open", comments=0, updated=None, who="ann"):
        now = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(updated if updated is not None else time.time()))
        return {"id": id_, "src": "jira", "key": id_, "title": "t " + id_, "url": "u/" + id_, "where": "jira", "status": status,
                "comments": comments, "updated": now, "created": now,
                "last": {"who": who, "text": "it fails again", "when": now, "url": "u/" + id_ + "#c"} if comments else None}

    def test_news(self):
        from mycenter.sources import lists
        lst, known = {"title": "OOM"}, {}
        old = time.time() - 30 * 86400
        touched = {**self.found("A-2", updated=old), "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}  # old, updated today
        first = lists.news(lst, [self.found("A-1"), touched], known, first=True)
        self.assertEqual([(i["id"], e["kind"]) for i, e in first], [("A-1", "new")])  # the first poll: only what was created lately
        again = lists.news(lst, [self.found("A-1"), self.found("A-2", updated=old)], known, first=False)
        self.assertEqual([i["id"] for i, _ in again], ["A-1"])  # its news stays until something newer
        out = dict((i["id"], e) for i, e in lists.news(lst, [self.found("A-1", comments=1), self.found("A-2", status="Done", updated=old),
                                                             self.found("A-3")], known, first=False))
        self.assertEqual((out["A-1"]["kind"], out["A-1"]["who"]), ("comments", "ann"))
        self.assertEqual((out["A-2"]["kind"], out["A-2"]["was"]), ("status", "Open"))
        self.assertEqual(out["A-3"]["kind"], "new")
        lists.news(lst, [self.found("A-3")], known, first=False)
        self.assertEqual(set(known), {"A-3"})  # what no longer matches is forgotten

    def test_switches(self):
        from mycenter.sources import lists
        lst, known = {"title": "OOM", "news": {"new": False, "comments": True, "status": False}}, {}
        self.assertEqual(lists.news(lst, [self.found("A-1")], known, first=False), [])  # new items: off
        out = lists.news(lst, [self.found("A-1", status="Done", comments=2)], known, first=False)
        self.assertEqual([e["kind"] for _, e in out], ["comments"])
        out = lists.news(lst, [self.found("A-1", status="Closed", comments=2)], known, first=False)
        self.assertEqual([e["kind"] for _, e in out], ["comments"])  # a status change: off; the comment stays the latest news

    def test_item(self):
        from mycenter.sources import lists
        it = self.found("A-1", comments=1)
        x = lists.item("l0", {"title": "OOM"}, it, {"kind": "comments", "who": "ann", "text": "it fails again", "when": it["updated"], "url": "u/A-1#c"})
        self.assertEqual((x["id"], x["group"], x["sub"], x["url"]), ("l0:A-1", "l0", "ann: it fails again", "u/A-1#c"))
        self.assertTrue(x["sig"].startswith("comments:"))  # ✕ hides it until the next news

    def test_slack_source(self):
        from unittest import mock
        from mycenter.sources import lists, slack
        answers = {"auth.test": {"ok": True, "team_id": "T1", "team": "Acme"},
                   "search.messages": {"ok": True, "messages": {"matches": [
                       {"ts": "1700000000.000100", "text": "OOM again on <@U2> box", "user": "U2", "username": "bob",
                        "permalink": "https://acme.slack.com/archives/C1/p1700000000000100", "channel": {"id": "C1", "name": "incidents"}}]}}}
        with mock.patch.object(slack, "workspaces", return_value=[{"token": "xoxp-1"}]), \
                mock.patch.object(connections.slack, "call", side_effect=lambda token, method, **kw: answers[method]), \
                mock.patch.object(slack, "_name", return_value="bob"):
            found = lists.slack({"title": "OOM", "match": {"slack": "OOM java17"}})
        self.assertEqual([(f["id"], f["key"], f["title"], f["author"]) for f in found],
                         [("slack:T1:C1:1700000000.000100", "#incidents", "OOM again on @bob box", "bob")])
        it = lists.item("l0", {"title": "OOM"}, found[0], {"kind": "new", "who": "bob", "when": found[0]["created"], "url": found[0]["url"]})
        self.assertEqual(it["sub"], "new · bob")

    def test_linear_source(self):  # no comment count in Linear: the latest comment's time stands for it
        from unittest import mock
        from mycenter.services import connections
        from mycenter.sources import lists, linear
        def issue(comment_at):
            c = {"nodes": [{"body": "still OOM", "createdAt": comment_at, "url": "l/c", "user": {"name": "ann"}}]} if comment_at else {"nodes": []}
            return {"data": {"searchIssues": {"nodes": [{"identifier": "FIS-5", "title": "OOM", "url": "l/FIS-5", "createdAt": "2026-11-01T10:00:00.000Z",
                                                         "updatedAt": "2026-11-20T10:00:00.000Z", "state": {"name": "Todo"}, "team": {"key": "FIS"}, "comments": c}]}}}["data"]
        lst, known = {"title": "OOM", "match": {"linear": "OOM"}}, {}
        with mock.patch.object(linear, "workspaces", return_value=[{"api_key": "k", "name": "fishin"}]):
            with mock.patch.object(connections.linear, "call", return_value=issue(None)):
                lists.news(lst, lists.linear(lst), known, first=False)
            with mock.patch.object(connections.linear, "call", return_value=issue("2026-11-21T09:00:00.000Z")):
                out = lists.news(lst, lists.linear(lst), known, first=False)
        self.assertEqual([(i["key"], e["kind"], e["who"]) for i, e in out], [("FIS-5", "comments", "ann")])

    def test_gitlab_source(self):  # #214: GitLab's own filters; a comment and a moved board column (a scoped label) are news
        from unittest import mock
        from mycenter.services import connections
        from mycenter.settings import config as cfgmod
        from mycenter.sources import lists
        asked = []

        def issue(notes, labels):
            def get(conf, path, timeout=30):
                asked.append(path)
                if "/notes?" in path:  # the newest person's note (a system note is GitLab's, not news)
                    return [{"id": 9, "system": True, "body": "added ~incident", "author": {"username": "maya"}, "created_at": "x"},
                            {"id": 8 + notes, "system": False, "body": f"note {notes}", "author": {"username": "leo"}, "created_at": "2026-11-20T10:00:00Z"}]
                return [{"iid": 12, "project_id": 77, "title": "Gateway timeouts", "state": "opened", "labels": labels, "user_notes_count": notes,
                         "created_at": "2026-11-01T10:00:00Z", "updated_at": f"2026-11-20T10:0{notes}:{len(labels[-1])}Z", "author": {"username": "maya"},
                         "web_url": "https://gitlab.example.com/acme/infra/-/issues/12", "references": {"full": "acme/infra#12"}}]
            return get
        lst, known = {"title": "Incidents", "match": {"gitlab": "project=acme/infra&labels=incident"}}, {}
        with mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [{"url": "https://gitlab.example.com"}] if kind == "gitlab" else []):
            with mock.patch.object(connections.gitlab, "get", issue(1, ["incident", "workflow::todo"])):
                first = lists.gitlab(lst)
                lists.news(lst, first, known, first=False)
            with mock.patch.object(connections.gitlab, "get", issue(2, ["incident", "workflow::todo"])):
                commented = lists.news(lst, lists.gitlab(lst), known, first=False)
            with mock.patch.object(connections.gitlab, "get", issue(2, ["incident", "workflow::doing"])):
                moved = lists.news(lst, lists.gitlab(lst), known, first=False)
        self.assertEqual((first[0]["key"], first[0]["where"], first[0]["status"]), ("infra#12", "acme/infra", "Opened · workflow::todo"))
        self.assertEqual([(e["kind"], e["who"], e["text"]) for _, e in commented], [("comments", "leo", "note 2")])
        self.assertEqual([e["kind"] for _, e in moved], ["status"])
        self.assertTrue(asked[0].startswith("/api/v4/projects/acme%2Finfra/issues?labels=incident&state=opened"), asked[0])
        self.assertEqual(lists.gl_query("type=merge_requests&group=acme")[0], "/api/v4/groups/acme/merge_requests")
        with self.assertRaises(ValueError):
            lists.gl_query("projectt=acme/infra")  # a filter GitLab does not know is said, not dropped

    def test_waits(self):  # each source's own rule decides; what waits goes into the tiles even without news
        from unittest import mock
        from mycenter.sources import lists
        it = self.found("A-1", comments=1)
        it["src"] = "jira"
        w = {"who": "ann", "text": "could you look?", "when": it["updated"], "url": "u/A-1#c", "why": {"asks_pattern": "could you"}, "verdict": "waits"}
        self.assertEqual(lists.waits({"title": "OOM"}, [it]), {})  # the list does not ask for it
        with mock.patch.dict(lists.WAITS, {"jira": lambda x, lst=None: w if x["id"] == "A-1" else None}):
            got = lists.waits({"title": "OOM", "waits": True}, [it, {**it, "id": "A-2"}])
        self.assertEqual(list(got), ["A-1"])
        x = lists.item("l0", {"title": "OOM"}, it, None, {**got["A-1"], "verdict": "waits"}, "waits")
        self.assertEqual((x["urgent"], x["news"], x["sub"], x["url"]), (True, "waits", "ann: could you look?", "u/A-1#c"))
        with mock.patch.dict(lists.WAITS, {"jira": lambda x: (_ for _ in ()).throw(RuntimeError("Jira down"))}):
            self.assertEqual(lists.waits({"title": "OOM", "waits": True}, [it]), {})  # a failing source: nothing waits, no crash


    def test_rules(self):  # where each item goes: the first rule that matches; a list without rules does what it did
        from mycenter.sources import lists
        it = self.found("A-1", comments=1)
        ev = {"kind": "comments", "who": "ann", "text": "it fails", "when": it["updated"]}
        waits_v, fyi_v = {"verdict": "waits", "who": "ann", "text": "could you?"}, {"verdict": "fyi", "who": "bob", "text": "fyi"}
        lst = {"title": "Jira", "rules": [{"verdict": "waits", "to": "waits"}, {"who": "renovate", "to": "hide"},
                                          {"verdict": "fyi", "to": "for information"}, {"news": "status", "to": "moved"}]}
        c = lists.compile_rules(lst["rules"])
        self.assertEqual(lists.place(lst, it, None, waits_v, c), ("waits", 0))
        self.assertEqual(lists.place(lst, it, None, fyi_v, c), ("for information", 2))  # shown even without news
        self.assertEqual(lists.place(lst, it, {**ev, "who": "renovate"}, None, c), ("hide", 1))
        self.assertEqual(lists.place(lst, it, {"kind": "status", "was": "Open"}, None, c), ("moved", 3))
        self.assertEqual(lists.place(lst, it, ev, None, c), ("", None))  # news no rule placed: the list's own pill
        self.assertEqual(lists.place(lst, it, None, None, c), (None, None))  # nothing to show
        self.assertEqual(lists.place({"title": "Jira", "waits": True}, it, None, waits_v, []), ("waits", None))  # no rules: as before
        self.assertEqual(lists.place({"title": "Jira"}, it, ev, None, []), ("", None))

    def test_pills(self):  # one fetch, several pills: each named target is a pill of the list
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2"), self.found("A-3")]
        verdicts = {"A-1": {"verdict": "waits", "who": "ann", "text": "?"}, "A-2": {"verdict": "fyi", "who": "bob", "text": "fyi"}}
        cfg = {"lists": [{"title": "Jira", "news": {"new": False, "comments": False, "status": False},
                          "rules": [{"verdict": "waits", "to": "waits"}, {"verdict": "fyi", "to": "for information"}]}]}
        with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                mock.patch.object(lists, "waits", return_value=verdicts), mock.patch.object(lists, "STATE_PATH", os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")):
            lists.poll()
        snap = lists.snapshot()
        self.assertEqual(snap["groups"], ["l0", "l0:for-information"])
        self.assertEqual(snap["labels"]["l0:for-information"], "Jira: for information")
        got = {(x["key"], x["group"], x["urgent"]) for x in snap["items"]}
        self.assertEqual(got, {("A-1", "l0", True), ("A-2", "l0:for-information", False), ("A-3", "l0", False)})  # A-3: no rule, no news: quiet (RAD-20)

    def test_calendar_keeps_a_source_across_restart(self):  # a calendar that fails after a restart: its last good meetings stay
        from unittest import mock
        from mycenter.sources import meetings
        soon = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
        later = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=26)).strftime("%Y-%m-%dT%H:%M:%SZ")
        old = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ex = [{"subject": "F1 Daily", "start": soon, "end": soon}, {"subject": "gone", "start": old, "end": old}]
        gc = [{"subject": "Greek", "start": later, "end": later}]
        conf = {"url": "https://calendar.example/ics", "name": "Google"}
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "calendar.json")
        with mock.patch.object(meetings, "STATE_PATH", path), mock.patch.object(meetings, "calendars", return_value=[("exchange", None), ("g", conf)]), \
                mock.patch.object(meetings, "rules", return_value={}), mock.patch.object(meetings, "_ical", return_value=gc), \
                mock.patch.dict(meetings._state, {"events": [], "by_src": {}, "errors": [], "ts": 0}):
            with mock.patch.object(meetings, "_exchange", return_value=ex):
                meetings.poll()
            meetings._state["by_src"] = {}  # a restart: nothing in memory
            with mock.patch.object(meetings, "_exchange", side_effect=RuntimeError("EWS: timeout")):
                meetings.poll()
            self.assertEqual([e["subject"] for e in meetings._state["events"]], ["F1 Daily", "Greek"])  # the old one is not brought back
            self.assertTrue(any("Exchange" in x for x in meetings._state["errors"]))

    def test_sources_read_again_when_a_session_finishes(self):  # busy → done: PRs and lists (Jira news among them) now, once a minute at most
        from unittest import mock
        from mycenter.board import watch
        with mock.patch.object(watch.prs, "refresh_soon") as p, \
                mock.patch.object(watch.lists, "refresh_soon") as li, mock.patch.dict(watch._was_busy, {}, clear=True), \
                mock.patch.dict(watch._done_at, {"t": 0.0}):
            watch.watch_done({"a": {"status": "busy"}, "b": {"status": "idle"}})
            watch.watch_done({"a": {"status": "busy"}, "b": {"status": "busy"}})  # b starts working: nothing
            self.assertEqual((p.call_count, li.call_count), (0, 0))
            watch.watch_done({"a": {"status": "idle"}, "b": {"status": "busy"}})  # a finished
            self.assertEqual((p.call_count, li.call_count), (1, 1))
            watch.watch_done({"a": {"status": "idle"}, "b": {"status": "waiting"}})  # b finished too, within the minute: no second read
            self.assertEqual(p.call_count, 1)
            watch._done_at["t"] -= watch.DONE_GAP
            watch.watch_done({"a": {"status": "busy"}, "b": {"status": "waiting"}})
            watch.watch_done({"b": {"status": "waiting"}})  # a's session ended while busy: it finished
            self.assertEqual(p.call_count, 2)

    def test_rename_stays_queued_until_it_takes_effect(self):  # iTerm2 taking the text is not Claude taking the command
        from unittest import mock
        from mycenter.sessions import assignments
        typed, queue = [], {"pending": {"s1": ["/rename A long name", "/color red"]}}
        def upd(f):
            f(assignments.normalize(queue))
        with mock.patch.object(actions, "type_line", side_effect=lambda tty, c: typed.append(c) or "ok"), \
                mock.patch.object(actions, "pending", side_effect=lambda sid=None: {k: [x["text"] for x in assignments.normalize(queue)["pending"][k]] for k in queue.get("pending", {})}), \
                mock.patch.object(actions, "update_state", side_effect=upd), mock.patch.object(actions.time, "sleep"), \
                mock.patch.dict(actions._sent, {}, clear=True):
            s = {"tty": "/dev/ttys001", "status": "idle", "name": "old"}
            actions.run_pending({"s1": s})
            self.assertEqual(typed, ["/rename A long name", "/color red"])
            self.assertEqual([x["text"] for x in queue["pending"]["s1"]], ["/rename A long name"])  # /color is done; the rename waits to be seen
            actions.run_pending({"s1": s})
            self.assertEqual(len(typed), 2)  # typed a moment ago: not again yet
            k = ("s1", "/rename A long name")
            actions._sent[k] = (actions._sent[k][0] - actions.RENAME_WAIT - 1, 1)
            actions.run_pending({"s1": s})
            self.assertEqual(typed[-1], "/rename A long name")  # not seen in time: typed once more
            actions._sent[k] = (actions._sent[k][0] - actions.RENAME_WAIT - 1, 2)
            actions.run_pending({"s1": s})
            self.assertNotIn("s1", queue["pending"])  # given up after RENAME_TRIES (the log says so)
            queue["pending"]["s1"] = ["/rename B"]
            actions.run_pending({"s1": {**s, "status": "busy", "name": "B"}})  # took effect: dropped, even while working
            self.assertNotIn("s1", queue["pending"])
            self.assertEqual(typed.count("/rename B"), 0)

    def test_session_name(self):  # S-8: made from the key and title; whole words up to 80 characters, "…" when cut
        from mycenter.sessions.actions import session_name
        self.assertEqual(session_name("ABC-1868  Take the tools archive"), "ABC-1868 Take the tools archive")
        long = "ABC-1868 Take the tools archive from the packages' tools-distribution and check every snapshot of it, twice"
        got = session_name(long)
        self.assertTrue(len(got) <= 80 and got.endswith("…") and long.startswith(got[:-1]), got)
        self.assertEqual(got, "ABC-1868 Take the tools archive from the packages' tools-distribution and…")
        self.assertEqual(len(session_name("x" * 200)), 80)  # no space to cut at: cut in the word

    def test_session_op_steps(self):  # a slow session operation: the steps its request goes through, for the page's placeholder
        from unittest import mock
        from mycenter.sessions import ops, workspace
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "wt", "ABC-1")
        with mock.patch.object(workspace, "_git", return_value=(0, "", "")), mock.patch.object(workspace, "_default_ref", return_value="origin/main"), \
                mock.patch.object(workspace, "settings", return_value={"fetch": True, "branch": {}}):
            ops.begin("op1")
            workspace.ensure_worktree("/repo", path, "ABC-1")
            ops.end()
            ops.step("terminal")  # after the request: no operation, nothing recorded
        self.assertEqual([x["code"] for x in ops.snapshot()["op1"]["steps"]], ["fetch", "worktree"])
        ops.begin({"not": "an id"})
        ops.step("jira")
        ops.end()
        self.assertEqual(set(ops.snapshot()), {"op1"})

    def test_placement_preview(self):  # CFG-10: the rules editor's preview: the board's own placement, then the edited rules'
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2"), self.found("A-3"), self.found("A-4", updated=time.time() - 30 * 86400)]
        verdicts = {"A-1": {"verdict": "waits", "who": "ann", "text": "?"}, "A-2": {"verdict": "fyi", "who": "bob", "text": "fyi"},
                    "A-3": {"verdict": "fyi", "who": "bot", "text": "build"}}
        rules = [{"verdict": "waits", "to": "waits"}, {"who": "bot", "to": "hide"}, {"verdict": "fyi", "to": "for information"}]
        for rs in (rules, []):  # with rules, and without (news into the list's pill, the rest quiet in it)
            cfg = {"lists": [{"title": "Jira", "match": {"jira": "q"}, "rules": rs}]}
            path = os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")
            with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                    mock.patch.object(lists, "waits", return_value=verdicts), mock.patch.object(lists, "STATE_PATH", path), \
                    mock.patch.object(lists.attention, "_compiled", return_value=[]):
                lists.poll()
                snap = lists.snapshot()
                known = json.dumps(lists._load())
                lst = cfg["lists"][0]
                pv = lists.placement(lst, rs)
                self.assertEqual(json.dumps(lists._load()), known)  # nothing marked, no news taken
                shown = {x["key"]: x["group"] for x in snap["items"] if not x.get("quiet")}  # RAD-20: None is quiet in the list
                gid = lambda to: "l0" if to in ("", "waits") else "l0:" + lists.slug(to)
                self.assertEqual({x["key"]: gid(x["from"]) for x in pv["items"] if x["from"] not in (None, "hide")}, shown)
                self.assertEqual([x["from"] == x["to"] for x in pv["items"]], [True] * 4)
                if rs:
                    self.assertEqual({x["key"]: (x["from"], x["was_rule"]) for x in pv["items"]},
                                     {"A-1": ("waits", 0), "A-2": ("for information", 2), "A-3": ("hide", 1), "A-4": (None, None)})
                    moved = lists.placement(lst, [rules[0], rules[2]])  # without "bot: hide", the build goes to the pill
                    self.assertEqual([(x["key"], x["from"], x["to"], x["rule"]) for x in moved["items"] if x["from"] != x["to"]],
                                     [("A-3", "hide", "for information", 1)])
                    self.assertEqual(lists.placement({**lst, "match": {"jira": "other"}}, rules)["state"], "unsaved")
                    self.assertEqual(lists.placement({"title": "New"}, rules)["state"], "unsaved")
                else:
                    self.assertEqual({x["key"]: x["from"] for x in pv["items"]}, {"A-1": "", "A-2": "", "A-3": "", "A-4": None})

    def test_draft_feed(self):  # the board under the edited rules: with the saved ones it is the snapshot itself
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2"), self.found("A-3")]
        other = [self.found("B-1")]
        verdicts = {"A-1": {"verdict": "waits", "who": "ann", "text": "?"}, "A-2": {"verdict": "fyi", "who": "bob", "text": "fyi"},
                    "A-3": {"verdict": "fyi", "who": "bot", "text": "build"}}
        rules = [{"verdict": "waits", "to": "waits"}, {"who": "bot", "to": "builds"}, {"verdict": "fyi", "to": "for information"}]
        cfg = {"lists": [{"title": "Jira", "match": {"jira": "q"}, "rules": rules}, {"title": "B", "match": {"jira": "b"}}]}
        src = lambda l: found if l["match"]["jira"] == "q" else other
        with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": src}, clear=True), \
                mock.patch.object(lists, "waits", side_effect=lambda l, f: {k: v for k, v in verdicts.items() if any(x["id"] == k for x in f)}), \
                mock.patch.object(lists, "STATE_PATH", os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")), \
                mock.patch.object(lists.attention, "_compiled", return_value=[]):
            lists.poll()
            snap = lists.snapshot()
            same = lists.placement(cfg["lists"][0], rules, draft=True)["feed"]
            self.assertEqual((same["groups"], same["labels"], same["items"]), (snap["groups"], snap["labels"], snap["items"]))
            moved = lists.placement(cfg["lists"][0], [rules[0], rules[2]], draft=True)["feed"]  # no "builds" pill: the build is for information
            self.assertEqual(moved["groups"], ["l0", "l0:for-information", "l1"])
            self.assertEqual({x["rid"]: x["group"] for x in moved["items"]},
                             {"A-1": "l0", "A-2": "l0:for-information", "A-3": "l0:for-information", "B-1": "l1"})
            self.assertEqual(lists.snapshot()["groups"], snap["groups"])  # the board itself is untouched

    def test_claude_writes_queries(self):  # two rounds: write, the board checks what each finds, Claude fixes; only what was asked
        from unittest import mock
        from mycenter.sources import querywriter as qw
        asked, answers = [], [({"title": "OOM", "queries": {"jira": "text ~ OOM", "github": "OOM", "slack": "OOM"}, "why": {"jira": "j"}}, 0.02),
                              ({"title": "OOM on Java 17", "queries": {"jira": "text ~ \"OutOfMemoryError\" AND text ~ \"Java 17\"", "github": "OutOfMemoryError"},
                                "why": {"jira": "both words", "github": "the error"}}, 0.03)]
        def ask(text, model):
            asked.append(text)
            return answers[len(asked) - 1]
        checked = []
        def preview(lst, n=5):
            checked.append(dict(lst["match"]))
            return {k: {"count": 50 if k == "jira" and len(checked) == 1 else 7, "titles": ["t"]} for k in lst["match"]}
        with mock.patch.object(qw, "_ask", side_effect=ask), mock.patch.object(qw.lists, "preview", side_effect=preview), \
                mock.patch.object(qw, "connected", return_value={"jira": ["https://jira.example.com"], "github": True}):
            j = qw.start("OOM on Java 17", ["jira", "github", "slack"], {"prefixes": ["ABC"], "repos": ["o/r"]}, "en")
            for _ in range(100):
                if qw.status(j["id"])["state"] != "running":
                    break
                time.sleep(0.02)
        r = qw.status(j["id"])
        self.assertEqual(r["state"], "done", r)
        self.assertEqual(r["result"]["queries"], answers[1][0]["queries"])
        self.assertEqual(r["cost"], 0.05)
        self.assertIn("ABC", asked[0])  # the user's work goes in
        self.assertNotIn("- slack:", asked[0])  # Slack is not connected: not asked for
        self.assertIn("found 50+", asked[1])  # Claude sees what the first queries found
        self.assertEqual(checked[0], {"jira": "text ~ OOM", "github": "OOM"})  # the unconnected source's query is dropped
        self.assertEqual(qw.start("", ["jira"], {}, "en")["error"], "empty")

    def test_claude_writes_queries_keeps_working_one(self):  # a fix that fails where the first query worked: the first stays
        from unittest import mock
        from mycenter.sources import querywriter as qw
        answers = iter([({"queries": {"jira": "text ~ payments"}, "why": {"jira": "a"}}, 0.01),
                        ({"queries": {"jira": "project = NOPE AND text ~ payments"}, "why": {"jira": "b"}}, 0.01)])
        prev = lambda lst, n=5: {"jira": {"error": "HTTP Error 400"}} if "NOPE" in lst["match"]["jira"] else {"jira": {"count": 4, "titles": []}}
        with mock.patch.object(qw, "_ask", side_effect=lambda t, m: next(answers)), mock.patch.object(qw.lists, "preview", side_effect=prev), \
                mock.patch.object(qw, "connected", return_value={"jira": ["https://j"]}):
            j = qw.start("payments", ["jira"], {}, "en")
            for _ in range(100):
                if qw.status(j["id"])["state"] != "running":
                    break
                time.sleep(0.02)
        r = qw.status(j["id"])["result"]
        self.assertEqual((r["queries"]["jira"], r["why"]["jira"], r["found"]["jira"]["count"]), ("text ~ payments", "a", 4))

    def test_placement_asks_verdicts_once(self):  # a verdict rule the saved rules lack: asked once, in the background, then kept
        import threading
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2")]
        cfg = {"lists": [{"title": "L", "match": {"jira": "q"}, "rules": [{"to": "pill"}]}]}
        calls, gate = [], threading.Event()
        def slow(lst, items):
            calls.append(1)
            gate.wait(5)
            return {"A-1": {"verdict": "waits", "who": "ann", "text": "?"}}
        with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                mock.patch.object(lists, "STATE_PATH", os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")), \
                mock.patch.object(lists.attention, "_compiled", return_value=[]):
            lists.poll()
            with mock.patch.object(lists, "waits", side_effect=slow):
                rules = [{"verdict": "waits", "to": "waits"}, {"to": "pill"}]
                a, b = lists.placement(cfg["lists"][0], rules), lists.placement(cfg["lists"][0], rules)
                self.assertTrue(a["pending"] and b["pending"])
                gate.set()
                for _ in range(50):
                    if not lists._verdicting:
                        break
                    time.sleep(0.05)
                c = lists.placement(cfg["lists"][0], rules)
            self.assertEqual(len(calls), 1)
            self.assertFalse(c["pending"])
            self.assertEqual({x["key"]: x["to"] for x in c["items"]}, {"A-1": "waits", "A-2": ""})

    def test_fresh(self):  # M-7: new: real news not opened yet; a place a rule gives is not news; opening it marks it seen
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2", updated=time.time() - 30 * 86400)]  # A-2: old, so not new on the first poll
        cfg = {"lists": [{"title": "L", "rules": [{"verdict": "fyi", "to": "for information"}]}]}
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")
        with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                mock.patch.object(lists, "waits", return_value={"A-2": {"verdict": "fyi", "who": "bob", "text": "fyi"}}), \
                mock.patch.object(lists, "STATE_PATH", path), mock.patch.dict(lists._seen, {}, clear=True):
            lists.poll()
            snap = {x["key"]: x for x in lists.snapshot()["items"]}
            self.assertEqual((snap["A-1"]["fresh"], snap["A-2"]["fresh"]), (True, False))  # A-1 is new (created now); A-2 only placed
            lists.seen(snap["A-1"]["id"], snap["A-1"]["sig"])
            lists.poll()
            self.assertFalse({x["key"]: x for x in lists.snapshot()["items"]}["A-1"]["fresh"])  # kept across polls

    def test_an_issue_that_only_came_to_me_leaves_the_top_once_opened(self):  # RAD-8: opening a new task is its action; news brings it back
        from unittest import mock
        from mycenter.sources import lists
        found = [self.found("A-1"), self.found("A-2")]
        cfg = {"lists": [{"title": "L", "rules": [{"verdict": "waits", "to": "waits"}]}]}
        path = os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")
        v = {"A-1": {"verdict": "waits", "who": "bob", "text": "assigned to you", "when": "2026-12-01T10:00:00", "assigned_only": True},
             "A-2": {"verdict": "waits", "who": "ann", "text": "can you look?", "when": "2026-12-01T10:00:00"}}
        with mock.patch.object(lists.cfgmod, "get", return_value=cfg), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                mock.patch.object(lists, "waits", side_effect=lambda l, f: v), \
                mock.patch.object(lists, "STATE_PATH", path), mock.patch.dict(lists._seen, {}, clear=True):
            lists.poll()
            snap = {x["key"]: x for x in lists.snapshot()["items"]}
            self.assertEqual((snap["A-1"]["urgent"], snap["A-2"]["urgent"], snap["A-1"].get("opens"), snap["A-2"].get("opens")), (True, True, True, None))
            n = lists.seen_version()
            lists.seen(snap["A-1"]["id"], snap["A-1"]["sig"])
            lists.seen(snap["A-2"]["id"], snap["A-2"]["sig"])
            self.assertGreater(lists.seen_version(), n)  # the Radar decides its top again
            snap = {x["key"]: x for x in lists.snapshot()["items"]}
            self.assertEqual((snap["A-1"]["urgent"], snap["A-2"]["urgent"]), (False, True))  # a question stays until answered
            v["A-1"] = {**v["A-1"], "when": "2026-12-01T12:00:00"}  # news
            lists._force.set()  # read again now
            lists.poll()
            self.assertTrue({x["key"]: x for x in lists.snapshot()["items"]}["A-1"]["urgent"])

    def test_jira_news_as_list(self):  # the old "questions" section is read as the "Jira" list; nothing else changes
        from mycenter.sources import lists
        q = {"days": 7, "interval": 120, "instances": ["sd.example.com"], "sources": {"mentions": True, "assigned": False, "assignments": False, "reported": True},
             "bot_patterns": ["^s-"]}
        cfg = lists.converted({"questions": q, "lists": [{"title": "OOM"}], "theme": "dawn"})
        self.assertNotIn("questions", cfg)
        self.assertEqual(cfg["theme"], "dawn")
        jira, oom = cfg["lists"]
        self.assertEqual((jira["title"], jira["preset"], oom["title"]), ("Jira", "jira", "OOM"))
        self.assertEqual(jira["match"]["jira"], "(comment ~ currentUser() OR reporter = currentUser()) AND updated >= -7d ORDER BY updated DESC")
        self.assertEqual((jira["match"]["jira_instances"], jira["interval"], jira["limit"]), (["sd.example.com"], 120, 100))
        self.assertEqual(jira["jira_rules"]["bot_patterns"], ["^s-"])  # Jira news's own settings go with it
        self.assertEqual([r.get("to") for r in jira["rules"]], ["waits", "fyi", "hide"])  # a code: named when shown
        self.assertIs(lists.converted(cfg), cfg)  # already a list: unchanged
        self.assertEqual(lists.converted({"theme": "dawn"}), {"theme": "dawn"})  # no Jira news: unchanged


    def test_github_issues_as_list(self):  # the old "issues" section is read as the "GitHub" list; off or absent: nothing
        from mycenter.sources import lists
        cfg = lists.converted({"issues": {"query": "is:issue is:open involves:@me", "interval": 90}, "questions": None})
        self.assertNotIn("issues", cfg)
        gh = cfg["lists"][0]
        self.assertEqual((gh["title"], gh["preset"], gh["match"]["github"], gh["interval"]), ("GitHub", "github", "is:issue is:open involves:@me", 90))
        self.assertEqual([(r["verdict"], r["to"]) for r in gh["rules"]],
                         [("waits", "waits"), ("assigned", "assigned"), ("mine", "mine"), ("involved", "involved")])
        self.assertEqual(lists.converted({"issues": None}), {"issues": None})  # switched off stays off
        both = lists.converted({"issues": {}, "questions": {"days": 14}})
        self.assertEqual([x["preset"] for x in both["lists"]], ["jira", "github"])

    def test_preset_pills_follow_language(self):  # a preset's pills are codes, named in the board's language when shown
        from unittest import mock
        from mycenter.sources import lists
        saved = {"title": "Jira", "preset": "jira", "rules": [{"verdict": "waits", "to": "waits"}, {"verdict": "fyi", "to": "для информации"},
                                                              {"verdict": "fyi", "to": "Mine"}, {"to": "hide"}]}
        cfg = lists.converted({"lists": [saved, {"title": "L", "rules": [{"to": "для информации"}]}]})
        self.assertEqual([r["to"] for r in cfg["lists"][0]["rules"]], ["waits", "fyi", "Mine", "hide"])  # a frozen name is its code again
        self.assertEqual(cfg["lists"][1]["rules"][0]["to"], "для информации")  # not a preset: the name is the user's
        self.assertIs(lists.converted(cfg), cfg)  # codes already: unchanged
        found = [self.found("A-1")]
        for lang, want in (("en", "Jira: for information"), ("ru", "Jira: для информации")):
            c = {**cfg, "language": lang, "lists": cfg["lists"][:1]}
            with mock.patch.object(lists.cfgmod, "get", return_value=c), mock.patch.dict(lists.SOURCES, {"jira": lambda l: found}, clear=True), \
                    mock.patch.object(lists, "waits", return_value={"A-1": {"verdict": "fyi", "who": "bob", "text": "fyi"}}), \
                    mock.patch.object(lists, "STATE_PATH", os.path.join(tempfile.mkdtemp(dir=TMP), "l.json")):
                lists.poll()
            snap = lists.snapshot()
            self.assertEqual(snap["labels"]["l0:fyi"], want)
            self.assertEqual(snap["named"], {"l0:fyi": ["Jira", "fyi"]})  # the page names it in its own language
            self.assertEqual([x["group"] for x in snap["items"]], ["l0:fyi"])

    def test_rules_for_all_lists(self):  # attention rules aimed at a list by its title, or at the feed a preset list replaced
        from mycenter.rules import attention
        from mycenter.sources import lists
        jira = {"id": "l0:jira:A-1", "kind": "jira", "key": "A-1", "title": "OOM", "sub": "ann: could you?", "who": "ann", "where": "jira",
                "when": time.strftime("%Y-%m-%dT%H:%M:%S"), "verdict": "waits", "why": {"list": "Jira"}}
        oom = {**jira, "id": "l1:jira:A-2", "kind": "list", "verdict": "fyi", "why": {"list": "OOM on Java 17"}}
        def act(rules, it):
            return (attention._attn("lists", it, attention.compile_rules(rules), time.time()) or {}).get("action")
        self.assertEqual(act([{"source": "Jira", "action": "hide"}], jira), "hide")  # by the list's title
        self.assertIsNone(act([{"source": "Jira", "action": "hide"}], oom))  # another list
        self.assertEqual(act([{"source": "questions", "state": "me", "action": "fyi"}], jira), "fyi")  # an old Jira news rule still works
        self.assertEqual(act([{"source": "lists", "state": "fyi", "action": "me"}], oom), "me")  # every list
        self.assertIsNone(act([{"source": "prs", "action": "hide"}], jira))
        cfg = {"lists": [{"title": "OOM on Java 17"}], "attention": {"rules": [
            {"source": "OOM on Java 17", "state": "fyi", "action": "hide"}, {"source": "Nope", "action": "hide"}]}}
        problems = attention.validate(cfg)
        self.assertEqual([p["path"] for p in problems], ["attention.rules[1].source"])  # a list's title is a source; an unknown name is not
        self.assertIn("lists", attention.STATES)
        self.assertTrue(lists)  # registered its view and names

class Choices(unittest.TestCase):
    """Criteria the user already prepared in the sources, offered as what a list or a Tasks group would hold."""

    def setUp(self):
        from mycenter.sources import choices
        self.c = choices

    def test_jira_filters_and_boards(self):
        from unittest import mock
        a, b = {"url": "https://a.example.com", "user": "u", "password": "p"}, {"url": "https://b.example.com/", "user": "u", "password": "p"}

        def get(inst, path):
            if inst is b:
                raise urllib.error.URLError("timed out")
            if path == "/rest/api/2/filter/favourite":
                return [{"id": 10, "name": "My bugs", "jql": "type = Bug"}, {"name": "no id"}]
            if path == "/rest/api/2/field":
                return [{"id": "summary"}, {"id": "customfield_10500", "schema": {"custom": "com.pyxis.greenhopper.jira:gh-sprint"}}]
            if path == "/rest/agile/1.0/board/7":  # found by a sprint: a board over several projects
                return {"id": 7, "name": "Team board", "type": "scrum"}
            if path.startswith("/rest/agile/1.0/board?"):
                return {"values": [{"id": 7, "name": "Team board", "type": "scrum"}, {"id": 8, "name": "Flow", "type": "kanban"}]}
            return {"filter": {"id": {"/rest/agile/1.0/board/7/configuration": 70, "/rest/agile/1.0/board/8/configuration": 80}[path]}}
        sprint = ["com.atlassian.greenhopper.service.sprint.Sprint@1f[id=1179,rapidViewId=7,state=ACTIVE,name=S 5]"]
        search = lambda inst, jql, fields, limit=100: [{"key": "ABC-1", "fields": {"project": {"key": "ABC"}, "customfield_10500": sprint}},
                                                       {"key": "ABC-2", "fields": {"project": {"key": "ABC"}, "customfield_10500": None}}]
        with mock.patch.object(self.c.cfgmod, "sources", lambda kind: [a, b] if kind == "jira" else []), \
                mock.patch.object(connections.jira, "get", get), mock.patch.object(self.c.connections.jira, "search", search):
            r = self.c.choices("jira")
        f, scrum, kanban = r["items"]
        self.assertEqual((f["kind"], f["name"], f["match"]), ("filter", "My bugs", {"jira": "filter = 10", "jira_instance": "a.example.com"}))
        self.assertEqual(f["group"]["query"], "filter = 10")
        self.assertEqual(scrum["match"]["jira"], "filter = 70")  # a board's list is its filter
        self.assertEqual((scrum["group"]["show"], scrum["group"]["board"]), ("sprint", 7))  # a scrum board's group: its sprint
        self.assertEqual(kanban["group"]["query"], "filter = 80")  # the project's board, after the sprint's
        self.assertEqual(self.c._board_ids([{"id": 1, "boardId": 9}, "x[rapidViewId=4,id=2]"]), [9, 4])  # Cloud, Server
        self.assertEqual(r["errors"][0]["instance"], "b.example.com")  # one that fails says so, the others still answer
        self.assertIn("unreachable", r["errors"][0]["error"])

    def test_github_repositories_without_projects_scope(self):
        from unittest import mock
        repos = json.dumps({"data": {"viewer": {"repositories": {"nodes": [{"nameWithOwner": "own/rep", "isArchived": False},
                                                                           {"nameWithOwner": "own/old", "isArchived": True}]}}}})

        def run(args):
            if "projectsV2" in args[-1]:
                raise RuntimeError("gh: your token has not been granted the required scopes")
            return repos
        from mycenter.services import connections
        with mock.patch.object(connections.github, "cli", lambda conf=None: "gh"), \
                mock.patch.object(connections.github, "run", lambda args, timeout=60, conf=None: run(args)):
            r = self.c.choices("github")
        self.assertEqual([i["match"] for i in r["items"]], [{"github": "repo:own/rep is:open"}])
        self.assertEqual(r["errors"][0]["kind"], "project")

    def test_slack_channels_or_missing_scope(self):
        from unittest import mock
        from mycenter.sources import slack
        ws = [{"name": "Acme", "token": "t"}, {"name": "Other", "token": "t2"}]

        def call(token, method, **kw):
            if token == "t2":
                raise slack.SlackError("users.conversations: missing_scope")
            return {"channels": [{"name": "builds", "purpose": {"value": "CI"}}]}
        with mock.patch.object(slack, "workspaces", lambda: ws), mock.patch.object(connections.slack, "call", call), \
                mock.patch.object(self.c.cfgmod, "secret", lambda ref: ref):
            r = self.c.choices("slack")
        self.assertEqual(r["items"][0]["match"], {"slack": "in:#builds"})
        self.assertIn("missing_scope", r["errors"][0]["error"])


class LinearCriteria(unittest.TestCase):
    """Linear's saved views, projects and teams: offered as list criteria, and read by a list."""

    def test_choices_views_first_favourites_projects_teams(self):
        from unittest import mock
        from mycenter.sources import choices, linear
        data = {"customViews": {"nodes": [{"id": "v1", "name": "Mine", "modelName": "Issue"}, {"id": "v2", "name": "Fav", "modelName": "Issue"},
                                          {"id": "v3", "name": "Roadmap", "modelName": "Project"}]},
                "favorites": {"nodes": [{"customView": {"id": "v2"}}]},
                "projects": {"nodes": [{"id": "p1", "name": "Launch"}]},
                "teams": {"nodes": [{"key": "ENG", "name": "Engineering", "cyclesEnabled": True}, {"key": "OPS", "name": "Ops"}]}}
        with mock.patch.object(linear, "workspaces", lambda: [{"name": "Acme", "api_key": "k"}]), \
                mock.patch.object(connections.linear, "call", lambda key, q, v=None: data), mock.patch.object(choices.cfgmod, "secret", lambda r: r):
            items = choices.choices("linear")["items"]
        self.assertEqual([i["name"] for i in items], ["Fav", "Mine", "Launch", "Engineering", "Ops"])  # a project view is not a list
        self.assertEqual(items[0]["match"], {"linear_view": "v2", "linear_workspace": "Acme"})
        self.assertEqual(items[2]["match"]["linear_filter"]["project"], {"id": {"eq": "p1"}})
        self.assertEqual(items[3]["group"], {"source": "linear", "instance": "Acme", "show": "sprint", "team": "ENG", "title": "Engineering"})
        self.assertNotIn("group", items[4])  # no cycles, no cycle group

    def test_list_reads_a_view_a_filter_or_a_search(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.sources import lists, linear, objects
        asked = []
        node = {"identifier": "ENG-1", "title": "T", "url": "u", "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-02T00:00:00Z"}

        def call(key, q, v=None):
            asked.append((q.split("(")[0].split()[-1] if q.startswith("query") else q, v))
            return {"v": {"r": {"nodes": [node]}}} if "customView" in q else {"r": {"nodes": [node]}, "searchIssues": {"nodes": [node]}}
        ws = [{"name": "Acme", "api_key": "k"}, {"name": "Other", "api_key": "k2"}]
        with mock.patch.object(linear, "workspaces", lambda: ws), mock.patch.object(connections.linear, "call", call), \
                mock.patch.object(lists.cfgmod, "secret", lambda r: r):
            self.assertEqual(len(lists.linear({"match": {"linear_view": "v1", "linear_workspace": "Acme"}})), 1)  # one workspace
            self.assertIn("customView", objects.linear.VIEW)
            self.assertEqual(asked[-1][1], {"id": "v1", "n": 30})
            lists.linear({"match": {"linear_filter": {"team": {"key": {"eq": "ENG"}}}}})
            self.assertEqual(len(asked), 3)  # every workspace when none is named
            self.assertEqual(asked[-1][1]["f"], {"team": {"key": {"eq": "ENG"}}})
            lists.linear({"match": {"linear": "crash", "linear_filter": {"team": {"key": {"eq": "ENG"}}}}})
            self.assertEqual((asked[-1][1]["t"], asked[-1][1]["f"]), ("crash", {"team": {"key": {"eq": "ENG"}}}))  # a search within the filter
            self.assertEqual(lists.linear({"match": {}}), [])
            asked.clear()
            with mock.patch.object(connections.linear, "call", lambda key, q, v=None: asked.append(v) or (
                    {"v": {"filterData": {"state": {"type": {"eq": "started"}}}}} if "filterData" in q else {"searchIssues": {"nodes": [node]}})):
                lists.linear({"match": {"linear": "crash", "linear_view": "v1", "linear_workspace": "Acme"}})
            self.assertEqual(asked[-1], {"t": "crash", "n": 30, "f": {"state": {"type": {"eq": "started"}}}})  # words within the view
        self.assertTrue(lists._uses({"match": {"linear_view": "v1"}}, "linear"))
        self.assertFalse(lists._uses({"match": {"linear": "  "}}, "linear"))
        self.assertTrue(lists._uses({"match": {"inbox": True}}, "inbox"))


class GithubProjects(unittest.TestCase):
    """GitHub Projects: a project's items as a view's filter and a query show them, with Status and Iteration; a list
    reads them (its status is the project's Status); the catalogue offers projects and their views."""

    ITEMS = {"repositoryOwner": {"projectV2": {"title": "Roadmap", "url": "https://github.com/orgs/acme/projects/7", "closed": False,
        "fields": {"nodes": [{}, {"name": "Priority", "options": [{"name": "P1"}]}, {"name": "Status", "options": [{"name": "Todo"}, {"name": "Doing"}, {"name": "Done"}]},
                             {"name": "Sprint", "configuration": {"iterations": [{"title": "S1", "startDate": "2026-11-16", "duration": 14}]}}]},
        "items": {"nodes": [
            {"id": "I1", "type": "ISSUE", "isArchived": False, "content": {"number": 5, "title": "Fix it", "url": "https://github.com/acme/app/issues/5",
             "state": "OPEN", "updatedAt": "2026-11-20T10:00:00Z", "createdAt": "2026-11-01T10:00:00Z", "author": {"login": "ann"},
             "repository": {"nameWithOwner": "acme/app", "name": "app"}, "assignees": {"nodes": [{"login": "me"}]},
             "comments": {"totalCount": 1, "nodes": [{"author": {"login": "ann"}, "body": "can you look?", "createdAt": "2026-11-20T10:00:00Z", "url": "u"}]}},
             "fieldValues": {"nodes": [{"name": "Doing", "field": {"name": "Status"}}, {"name": "P1", "field": {"name": "Priority"}},
                                       {"title": "S1", "startDate": "2026-11-16", "duration": 14, "field": {"name": "Sprint"}}]}},
            {"id": "I2", "type": "DRAFT_ISSUE", "isArchived": False, "content": {"title": "An idea", "updatedAt": "2026-11-19T10:00:00Z",
             "createdAt": "2026-11-19T10:00:00Z", "creator": {"login": "me"}, "assignees": {"nodes": []}},
             "fieldValues": {"nodes": [{"name": "Todo", "field": {"name": "Status"}}]}},
            {"id": "I3", "type": "ISSUE", "isArchived": True, "content": {}, "fieldValues": {"nodes": []}}]}}}}

    def test_ref(self):
        from mycenter.sources import ghprojects as g
        self.assertEqual(g.ref("acme/7"), ("acme", 7))
        self.assertEqual(g.ref("https://github.com/orgs/acme/projects/7/views/2"), ("acme", 7))
        self.assertEqual(g.ref("https://github.com/users/me/projects/1"), ("me", 1))
        self.assertIsNone(g.ref("acme"))

    def test_items_with_a_view_filter(self):
        from unittest import mock
        from mycenter.sources import ghprojects as g
        calls = []

        def gql(query, **v):
            calls.append(v)
            if "view(number" in query:
                return {"repositoryOwner": {"projectV2": {"view": {"name": "Mine", "filter": "assignee:@me"}}}}
            return self.ITEMS
        with mock.patch.object(g, "_gql", gql):
            r = g.items("acme/7", view=2, query="status:Doing")
        self.assertEqual(calls[-1]["q"], "assignee:@me status:Doing")  # GitHub applies the view's filter and the query
        self.assertEqual((r["status"]["name"], r["status"]["options"], r["iteration"]), ("Status", ["Todo", "Doing", "Done"], "Sprint"))
        self.assertEqual([(i["type"], i["status"]) for i in r["items"]], [("ISSUE", "Doing"), ("DRAFT_ISSUE", "Todo")])  # the archived one is not
        self.assertEqual(r["items"][0]["iteration"]["title"], "S1")

    def test_missing_scope_says_what_to_do(self):
        from unittest import mock
        from mycenter.sources import ghprojects as g
        fail = subprocess.CompletedProcess([], 1, stdout="", stderr="Your token has not been granted the required scopes ... ['read:project']")
        from mycenter.services import connections
        with mock.patch.object(connections.config, "source", lambda k: {"cli": "gh"}), \
                mock.patch.object(connections.subprocess, "run", lambda *a, **k: fail):
            with self.assertRaises(RuntimeError) as cm:
                g.items("acme/7")
        self.assertIn("gh auth refresh -s read:project", str(cm.exception))

    def test_a_list_reads_the_project(self):
        from unittest import mock
        from mycenter.sources import ghprojects as g, lists
        with mock.patch.object(g, "_gql", lambda query, **v: self.ITEMS):
            found = lists.github({"title": "Roadmap", "match": {"github_project": "acme/7"}})
        issue, draft = found
        self.assertEqual((issue["key"], issue["status"], issue["where"]), ("app#5", "Doing", "Roadmap · acme/7"))
        self.assertEqual((draft["key"], draft["url"], draft["status"]), ("draft", "https://github.com/orgs/acme/projects/7", "Todo"))
        self.assertTrue(lists._uses({"match": {"github_project": "acme/7"}}, "github"))
        with mock.patch("mycenter.sources.issues._login", lambda: "me"):
            self.assertEqual(lists._waits_github(issue)["verdict"], "waits")  # assigned to me, and the last comment asks
            self.assertIsNone(lists._waits_github(draft)["alt"])

    def test_choices_offer_projects_and_their_views(self):
        from unittest import mock
        from mycenter.sources import choices, ghprojects as g
        from mycenter.services import connections
        with mock.patch.object(connections.github, "cli", lambda conf=None: "gh"), \
                mock.patch.object(connections.github, "run", lambda args, timeout=60, conf=None: json.dumps({"data": {"viewer": {"repositories": {"nodes": []}}}})), \
                mock.patch.object(g, "mine", lambda: [{"owner": "acme", "number": 7, "title": "Roadmap", "url": "x"}]), \
                mock.patch.object(g, "views", lambda o, n: ("Roadmap", [{"number": 1, "name": "All", "filter": None},
                                                                      {"number": 2, "name": "Mine", "filter": "assignee:@me"}], True)):
            items = choices.choices("github")["items"]
        self.assertEqual([(i["kind"], i["match"]) for i in items],
                         [("project", {"github_project": "acme/7", "github_project_query": "is:open"}),
                          ("view", {"github_project": "acme/7", "github_project_view": 2})])  # a view without a filter is the project itself
        # Tasks groups: a project with iterations is its current iteration (like a Jira sprint); a view is a project group
        self.assertEqual(items[0]["group"], {"source": "github", "show": "sprint", "project": "acme/7", "title": "Roadmap · {sprint}"})
        self.assertEqual(items[1]["group"]["view"], 2)


class CommonDiff(unittest.TestCase):
    """SRC-6: news comes from comparing a poll with the last one, by one diff for every source; pull requests and list
    items only name its changes."""

    def test_the_diff(self):
        from mycenter.sources import events as e
        spec = {"head": e.VALUE, "conflict": e.BECAME, "approved": e.ADDED, "comments": e.MORE}
        old = {"head": "a", "conflict": False, "approved": ["ann"], "comments": 2}
        new = {"head": "b", "conflict": True, "approved": ["ann", "bob", "cy"], "comments": 5}
        self.assertEqual(e.changes(old, new, spec), [{"field": "head", "was": "a", "now": "b"}, {"field": "conflict"},
                                                     {"field": "approved", "who": "bob"}, {"field": "approved", "who": "cy"}, {"field": "comments", "n": 3}])
        self.assertEqual(e.changes(None, new, spec), [])  # the first poll: no news
        self.assertEqual(e.changes(new, new, spec), [])

    def test_every_polled_source_uses_it(self):
        import inspect
        from mycenter.sources import lists, prs
        for fn in (prs._events, lists.news):
            self.assertIn("events.changes(", inspect.getsource(fn), fn.__name__)


if __name__ == "__main__":
    unittest.main()
