"""mycenter/board: cloning the repository of a PR, a calendar address that holds nothing.
Run: python3 -m unittest discover -s tests"""
import os, subprocess, tempfile, time, unittest

from home import TMP  # first: the test home, before mycenter reads it
from mycenter.settings import config, i18n


class PrClone(unittest.TestCase):
    """A PR whose repository is not on this computer: where to clone it, and the clone itself."""

    @classmethod
    def setUpClass(cls):
        from mycenter.board import repos
        cls.board = repos  # clones live in board/repos.py
        cls.pr = {"key": "gh:own/rep#1", "src": "GH", "repo": "rep", "project": "own", "url": "https://github.com/own/rep/pull/1"}

    @staticmethod
    def git_clone_of(d, url):  # a directory that looks like a clone of url
        os.makedirs(d)
        subprocess.run(["git", "init", "-q", d], check=True)
        subprocess.run(["git", "-C", d, "remote", "add", "origin", url], check=True)

    def test_target_is_the_root_with_clones_from_the_same_place(self):
        from unittest import mock
        top = tempfile.mkdtemp(dir=TMP)
        work, gh = os.path.join(top, "work"), os.path.join(top, "gh")
        os.makedirs(work)
        self.git_clone_of(os.path.join(gh, "other"), "https://github.com/own/other.git")
        with mock.patch.object(self.board.actions, "config", return_value={"roots": [work, gh]}):
            self.assertEqual(self.board.clone_target(self.pr), os.path.join(gh, "rep"))
            os.makedirs(os.path.join(gh, "rep"))  # the name is taken: the owner goes into it
            self.assertEqual(self.board.clone_target(self.pr), os.path.join(gh, "rep-own"))

    def test_clone(self):
        from unittest import mock
        from mycenter.settings import i18n as i18n_
        top = tempfile.mkdtemp(dir=TMP)
        mine = os.path.join(top, "rep")
        self.git_clone_of(mine, "https://github.com/own/rep.git")
        self.assertEqual(self.board.clone_repo(self.pr, mine), mine)  # an existing clone is taken as it is
        self.git_clone_of(os.path.join(top, "x"), "https://github.com/own/x.git")
        with self.assertRaises(i18n_.UserError):  # a clone of another repository
            self.board.clone_repo(self.pr, os.path.join(top, "x"))
        os.makedirs(os.path.join(top, "busy"))
        open(os.path.join(top, "busy", "f"), "w").close()
        with self.assertRaises(i18n_.UserError):  # a directory with something else in it
            self.board.clone_repo(self.pr, os.path.join(top, "busy"))
        done = subprocess.CompletedProcess([], 0, "", "")
        with mock.patch.object(self.board.subprocess, "run", return_value=done) as run:
            self.assertEqual(self.board.clone_repo(self.pr, os.path.join(top, "new")), os.path.join(top, "new"))
        self.assertEqual(run.call_args[0][0], ["gh", "repo", "clone", "https://github.com/own/rep", os.path.join(top, "new")])
        bb = {"key": "bb:P/r#2", "src": "BB", "repo": "r", "project": "P", "url": "https://bb.example/projects/P/repos/r/pull-requests/2"}
        failed = subprocess.CompletedProcess([], 128, "", "Cloning into...\nfatal: Authentication failed\n")
        with mock.patch.object(self.board.subprocess, "run", return_value=failed) as run, self.assertRaises(i18n_.UserError) as ctx:
            self.board.clone_repo(bb, os.path.join(top, "r"))
        self.assertEqual(run.call_args[0][0], ["git", "clone", "https://bb.example/scm/p/r.git", os.path.join(top, "r")])
        self.assertEqual((ctx.exception.code, ctx.exception.kw["error"]), ("clone_failed", "fatal: Authentication failed"))  # git's last line

    def test_bb_address_like_the_other_clones(self):  # cloned over ssh before: the new clone goes over ssh too
        from unittest import mock
        d = tempfile.mkdtemp(dir=TMP)
        os.makedirs(os.path.join(d, ".git"))
        bb = {"src": "BB", "repo": "r", "project": "P", "url": "https://bb.example/projects/P/repos/r/pull-requests/2"}
        with mock.patch.object(self.board.actions, "projects", return_value=[d]), \
                mock.patch.object(self.board.workspace, "_git", return_value=(0, "ssh://git@bb.example:7999/fps/web.git", "")), \
                mock.patch.object(self.board.links, "repo_of", return_value={"host": "bb"}):
            self.assertEqual(self.board._bb_clone_url(bb), "ssh://git@bb.example:7999/p/r.git")


class ICalAddress(unittest.TestCase):
    """An iCal calendar whose address is a reference that holds nothing: said plainly, not as urllib's error; a check
    that passes makes the feeds poll at once."""

    def test_missing_reference_is_named(self):
        from mycenter.services import ical
        config._keychain.clear()
        with self.assertRaises(i18n.UserError) as cm:
            ical.address({"url": "keychain:mycenter-test-no-such-entry", "name": "Personal"})
        self.assertIn("keychain:mycenter-test-no-such-entry", str(cm.exception))
        self.assertIn("iCal", str(cm.exception))
        self.assertEqual(ical.address({"url": " https://example.com/basic.ics "}), "https://example.com/basic.ics")

    def test_poll_error_is_the_plain_one(self):
        from unittest import mock
        from mycenter.sources import meetings
        with mock.patch.object(meetings, "calendars", lambda: [("ical:x", {"url": "keychain:mycenter-test-no-such-entry", "name": "Personal"})]), \
                mock.patch.object(meetings, "rules", lambda: {}):
            meetings.poll()
        err = meetings._state["errors"][0]
        self.assertTrue(err.startswith("iCal Personal: no calendar address"), err)
        self.assertNotIn("unknown url type", err)

    def test_a_passing_check_refreshes_the_feeds(self):
        from unittest import mock
        from mycenter.board import configure
        with mock.patch.object(configure, "_settings_test", lambda kind, conf: {"ok": True}), \
                mock.patch.object(configure.feed, "refresh_all") as ra:
            configure.settings_test("ical", {})
            configure.settings_test("list", {})  # a list's check does not touch the sources' feeds
        self.assertEqual(ra.call_count, 1)
        with mock.patch.object(configure, "_settings_test", lambda kind, conf: {"ok": False}), \
                mock.patch.object(configure.feed, "refresh_all") as ra:
            configure.settings_test("ical", {})
        ra.assert_not_called()


class SavedAt(unittest.TestCase):
    """docs/rules.md CFG-22: a change from Claude answers with when it was saved, and the sources are read again."""

    def test_patch_answers_its_time(self):
        import time
        from unittest import mock
        from mycenter.board import configure
        t0 = time.time()
        with mock.patch.object(configure.confgate, "patch", lambda p, why, base=None: {"id": "h1"}), \
                mock.patch.object(configure.feed, "refresh_all") as ra:
            r = configure.cc_call("patch", {"patch": {"theme": "dawn"}, "why": "x"})
        self.assertEqual(r["id"], "h1")
        self.assertTrue(t0 <= r["saved_at"] <= time.time())
        ra.assert_called_once()


class DraftPreviews(unittest.TestCase):
    """docs/rules.md CFG-23: Claude checks a draft Tasks group or list as Settings does; nothing is saved."""

    def test_group_and_query(self):
        from unittest import mock
        from mycenter.board import configure
        from mycenter.settings import config
        before = config.user_config()
        got = {"count": 2, "issues": [{"key": "ABC-1"}], "auto": None, "url": "u", "title": "Mine"}
        with mock.patch.object(configure.tasks, "preview", lambda g: got if g == {"source": "jira", "jql": "x"} else None), \
                mock.patch.object(configure.lists, "preview", lambda d: {"jira": {"count": 3, "titles": ["ABC-2 t"]}} if d.get("match") else {}), \
                mock.patch.object(configure.confgate, "patch") as patch:
            self.assertEqual(configure.cc_call("preview-group", {"draft": {"source": "jira", "jql": "x"}}), got)
            self.assertEqual(configure.cc_call("preview-query", {"draft": {"title": "W", "match": {"jira": "x"}}}),
                             {"found": {"jira": {"count": 3, "titles": ["ABC-2 t"]}}})
            self.assertIn("error", configure.cc_call("preview-query", {"draft": {"title": "W"}}))
            self.assertIn("error", configure.cc_call("preview-group", {"draft": "x"}))
            patch.assert_not_called()
        with mock.patch.object(configure.tasks, "preview", side_effect=RuntimeError("JQL: bad field")):
            self.assertEqual(configure.cc_call("preview-group", {"draft": {"source": "jira"}}), {"error": "JQL: bad field"})
        self.assertEqual(config.user_config(), before)


class BoardDiff(unittest.TestCase):
    """docs/rules.md CFG-25: a change seen before it is written, as a difference on the board; nothing saved."""

    def test_the_draft_is_seen_by_one_thread_only(self):
        import threading
        from mycenter.settings import config
        saved, seen = config.get(), []
        with config.drafted({"theme": "comic"}):
            self.assertEqual((config.get(), config.drafting()), ({"theme": "comic"}, True))
            t = threading.Thread(target=lambda: seen.append(config.get()))
            t.start(); t.join()
        self.assertEqual((seen, config.get(), config.drafting()), ([saved], saved, False))

    def test_a_draft_queues_no_model_check(self):
        from unittest import mock
        from mycenter.board import checks
        from mycenter.settings import config
        with mock.patch.object(checks, "settings", lambda: (True,)), mock.patch.object(checks, "consent", lambda: "yes"), \
                mock.patch.dict(checks._pending, {}, clear=True):
            with config.drafted({"x": 1}):
                checks.verdict("m:draft", "s1", {"kind": "mail"})
            self.assertEqual(dict(checks._pending), {})
            checks.verdict("m:saved", "s1", {"kind": "mail"})
            self.assertEqual(list(checks._pending), [checks.key("m:saved", "s1")])

    def test_settings_whole_config(self):  # CFG-25: Settings sends the whole config it would save
        from unittest import mock
        from mycenter.board import preview, radar
        from mycenter.settings import config
        tops = lambda d, l, n, j: {"top": [{"ref": "t:" + str(config.get().get("theme")), "kind": "jira", "obj": {"key": "ABC-1"}}]}
        with mock.patch.object(radar, "compute", tops):
            d = preview.board_diff(whole={**config.user_config(), "theme": "comic"})
        self.assertEqual((d["radar"]["n_leave"], d["radar"]["n_come"], d["radar"]["come"][0]["ref"]), (1, 1, "t:comic"))

    def test_rows_leave_and_come(self):
        from unittest import mock
        from mycenter.board import preview, radar
        from mycenter.settings import config, confgate
        def entry(ref, kind, **obj):
            return {"ref": ref, "kind": kind, "action": radar.action_of(kind), "obj": obj}
        def compute(dismissed, later, now, journal):  # what the board would show under the config get() gives now
            off = (config.get().get("radar") or {}).get("place", {}).get("review") == "off"
            top = [entry("pr:1", "pr", repo="r", id=1, title="Mine")] + ([] if off else [entry("pr:2", "review", repo="r", id=2, title="Theirs")])
            journal["touched"] = True
            return {"top": top}
        before = config.user_config()
        with mock.patch.object(radar, "compute", compute), mock.patch.object(radar, "save_journal") as save, \
                mock.patch.object(confgate, "_save") as write:
            d = preview.board_diff({"radar": {"place": {"review": "off"}}})
            save.assert_not_called(); write.assert_not_called()
        self.assertEqual(d["radar"], {"leave": [{"ref": "pr:2", "action": "review", "title": "r#2 Theirs"}], "come": [],
                                      "n_leave": 1, "n_come": 0, "stay": 1})
        self.assertEqual((d["needs_read"], d["tasks"]), ([], []))
        self.assertEqual(config.user_config(), before)
        with mock.patch.object(radar, "compute", compute):
            self.assertEqual(preview.board_diff({"prs": {"interval": 90}})["needs_read"], ["prs"])  # read by the sources
            with self.assertRaises(confgate.Refused):  # refused as the patch would be (CFG-21)
                preview.board_diff({"mail": {"rules": [{"subject": "x", "action": "hide"}]}})


class BoardSuggests(unittest.TestCase):
    """docs/rules.md CFG-27: the board proposes a setting from what it sees, one at a time; apply is undone alone."""

    def setUp(self):
        import tempfile
        from unittest import mock
        from mycenter.board import suggest
        from mycenter.rules import attention
        from mycenter.settings import config
        self.saved, self.dir = config.user_config(), tempfile.mkdtemp()
        self.patches = [mock.patch.object(suggest, "PATH", os.path.join(self.dir, "suggest.json")),
                        mock.patch.object(attention, "HITS", {}),
                        mock.patch.object(suggest, "_fail_signals", lambda now: []),
                        mock.patch.object(suggest, "_empty_signals", lambda now: [])]
        for p in self.patches:
            p.start()
        suggest._cache.update(at=0.0, list=None, effect={})

    def tearDown(self):
        from mycenter.settings import config
        for p in self.patches:
            p.stop()
        config.save_user_config(self.saved)

    def test_rows_marked_seen_again_and_again(self):
        from unittest import mock
        from mycenter.board import fixrow, suggest
        from mycenter.rules import attention
        from mycenter.settings import confgate
        items = {f"k{i}": {"author": "dependabot", "repo": f"r{i}"} for i in range(4)}
        with mock.patch.object(fixrow, "_item", lambda s, i: items.get(i)), \
                mock.patch.object(attention, "_views", {"prs": lambda p: {"who": p["author"], "where": "o/" + p["repo"]}}):
            confgate.patch({"attention": {"rules": []}}, "clean")
            for i in ("k0", "k1", "k1"):  # the same row twice counts once
                suggest.note_seen("prs", i)
            self.assertEqual([s for s in suggest.signals() if s["kind"] == "seen"], [])
            suggest.note_seen("prs", "k2")
            s = [s for s in suggest.signals() if s["kind"] == "seen"]
            self.assertEqual([(x["id"], x["n"]) for x in s], [("seen:prs:who:dependabot", 3)])
            rule = s[0]["patch"]()["attention"]["rules"][0]
            self.assertEqual((rule["who"], rule["action"]), ("^dependabot$", "hide"))
            confgate.patch({"attention": {"rules": [rule]}}, "a rule covers them")
            self.assertEqual([s for s in suggest.signals() if s["kind"] == "seen"], [])  # decided already: not proposed

    def test_a_rule_that_never_decides(self):
        import time
        from mycenter.board import suggest
        from mycenter.rules import attention
        from mycenter.settings import config, confgate
        a, b = {"source": "prs", "who": "^ann$", "action": "hide"}, {"source": "prs", "who": "^bob$", "action": "fyi"}
        confgate.patch({"attention": {"rules": [a]}}, "a")
        now = time.time()
        self.assertEqual(suggest.signals(now), [])  # first seen now
        idle = [s for s in suggest.signals(now + 15 * 86400) if s["kind"] == "idle"]
        self.assertEqual(len(idle), 1)
        confgate.patch({"attention": {"rules": [b, a]}}, "b added after it was proposed")
        with config.drafted({"attention": {"rules": [a]}}):
            attention.HITS.clear()
            attention._attn("prs", {"x": 1}, attention.compile_rules([a]), now)
        self.assertEqual(attention.HITS, {})  # a draft's preview is no hit
        attention.HITS[attention.fingerprint(b)] = now + 14 * 86400
        late = now + 15 * 86400
        with __import__("unittest").mock.patch.object(suggest.time, "time", lambda: late):
            r = suggest.apply(idle[0]["id"])
        self.assertEqual(config.user_config()["attention"]["rules"], [b])  # built from the rules of now: b stays
        confgate.patch({"language": "en"}, "later")
        confgate.undo(r["id"])
        self.assertEqual(config.user_config()["attention"]["rules"], [b, a])
        self.assertEqual(config.user_config()["language"], "en")

    def test_one_at_a_time_not_now_and_off(self):
        from unittest import mock
        from mycenter.board import suggest
        from mycenter.settings import confgate
        two = [{"id": "fail:prs:1", "kind": "fail", "act": "claude", "args": {}}, {"id": "empty:X", "kind": "empty", "act": "claude", "args": {}}]
        with mock.patch.object(suggest, "signals", lambda now=None: two):
            self.assertEqual(suggest.current()["suggestion"]["id"], "fail:prs:1")
            suggest.quiet("fail:prs:1")
            self.assertEqual(suggest.current()["suggestion"]["id"], "empty:X")
            confgate.patch({"radar": {"suggest": False}}, "off")
            self.assertEqual(suggest.current(), {})
        self.assertIn("error", suggest.apply("idle:nothing"))

    def test_signals_of_sources_and_lists(self):
        import time
        from unittest import mock
        from mycenter.board import suggest
        from mycenter.sources import feed, lists
        for p in self.patches[2:]:
            p.stop()
        self.patches = self.patches[:2]
        now = time.time()
        st = {"prs": {"enabled": True, "failing": now - 31 * 60, "errors": ["401"]}, "mail": {"enabled": True, "failing": now - 600, "errors": ["x"]}}
        with mock.patch.object(feed, "status", lambda: st):
            self.assertEqual([s["id"] for s in suggest._fail_signals(now)], [f"fail:prs:{int(now - 31 * 60)}"])
        slots = {"Old": {"first": now - 20 * 86400, "found_at": now - 15 * 86400}, "Busy": {"first": now - 20 * 86400, "found_at": now - 3600}, "New": {"first": now - 86400}}
        with mock.patch.object(lists, "_load", lambda: slots), mock.patch.object(lists, "lists", lambda: [{"title": t} for t in slots]):
            self.assertEqual([(s["id"], s["args"]["days"]) for s in suggest._empty_signals(now)], [("empty:Old", 15)])


class FixFromTheRow(unittest.TestCase):
    """docs/rules.md CFG-26: the board proposes rules for rows like this one, with their effect; a pick is undone alone."""

    def test_candidates_and_apply(self):
        from unittest import mock
        from mycenter.board import fixrow, preview
        from mycenter.rules import attention
        from mycenter.settings import config, confgate
        from mycenter.sources import mail, prs
        pr = {"key": "gh:o/r#5", "author": "dependabot", "project": "o", "repo": "r"}
        effect = {"radar": {"n_leave": 2, "n_come": 0, "leave": [{"title": "r#5"}], "come": []}}
        saved = config.user_config()
        try:
            with mock.patch.object(prs, "snapshot", lambda: {"mine": [], "reviews": [pr]}), \
                    mock.patch.object(attention, "_views", {"prs": lambda p: {"who": p["author"], "where": f"{p['project']}/{p['repo']}"}}), \
                    mock.patch.object(preview, "board_diff", lambda patch, who: effect):
                r = fixrow.candidates("prs", "gh:o/r#5", "hide")
                self.assertEqual([c["label"] for c in r["candidates"]],
                                 [{"by": "dependabot", "in": None}, {"by": None, "in": "o/r"}, {"by": "dependabot", "in": "o/r"}])
                first = r["candidates"][0]["patch"]["attention"]["rules"][0]
                self.assertEqual((first["who"], first["action"], first["source"]), ("^dependabot$", "hide", "prs"))
                self.assertEqual(r["candidates"][0]["effect"]["n_leave"], 2)
                self.assertIn("error", fixrow.candidates("prs", "gh:o/r#9", "hide"))  # gone from its source
                self.assertEqual(fixrow.candidates("prs", "gh:o/r#5", "fyi").keys(), {"error"})
            with mock.patch.object(mail, "snapshot", lambda: {"items": [{"id": "m1", "addr": "Billing@Shop.example"}]}), \
                    mock.patch.object(preview, "board_diff", lambda patch, who: effect):
                m = fixrow.candidates("mail", "m1", "hide")["candidates"]
                self.assertEqual(m[0]["label"], {"sender": "billing@shop.example"})
                self.assertEqual(m[0]["patch"]["mail"]["robot_patterns"][-1], r"billing@shop\.example")
                self.assertEqual(fixrow.candidates("mail", "m1", "me"), {"candidates": []})  # no mail rules (MAIL-6)
            from mycenter.sources import feed
            with mock.patch.object(feed, "refresh_all"):
                confgate.patch({"theme": "dawn"}, "before")
                a = fixrow.apply(r["candidates"][0]["patch"], "From a Radar row: By dependabot")
                confgate.patch({"language": "en"}, "after")
            self.assertEqual(config.user_config()["attention"]["rules"][0]["who"], "^dependabot$")
            self.assertEqual(confgate.history()[1]["who"], "board")
            confgate.undo(a["id"])  # the rule goes, the later change stays (CFG-20)
            self.assertFalse((config.user_config().get("attention") or {}).get("rules"))
            self.assertEqual(config.user_config()["language"], "en")
        finally:
            config.save_user_config(saved)


class Notifications(unittest.TestCase):
    """SRC-11, MAIL-4: a robot's mail about a pull request is not shown with it nor waits for me: the pull request's own
    source says what changed. A person's mail about it is a conversation of its own and stays."""

    def test_not_merged_into_the_pull_request(self):
        from unittest import mock
        from mycenter.board import views
        pr = {"key": "bb:PROJ/svc#12", "url": "https://bb.example.com/projects/PROJ/repos/svc/pull-requests/12", "keys": [], "repo": "svc",
              "project": "PROJ", "branch": "b", "id": 12, "title": "t", "role": "author", "src": "BB", "category": "review", "reasons": []}
        m = lambda i, subj, group: {"id": i, "subject": subj, "group": group, "preview": "", "keys": [], "from": "x", "read": False}
        mails = [m("bb", "PROJ/svc - Pull request #12: fix", "robot"), m("person", "PROJ/svc - Pull request #12: fix", "me")]
        with mock.patch.object(views.prs, "snapshot", return_value={"mine": [pr], "reviews": []}), \
             mock.patch.object(views.mail, "snapshot", return_value={"items": mails}), \
             mock.patch.object(views.attention, "annotate", side_effect=lambda src, items: items):
            got = {x["id"]: x["needs_me"] for x in views.mail_view()["items"]}
            p = views.pr_view()["mine"][0]
        self.assertNotIn("notes", p)
        self.assertEqual(got, {"bb": False, "person": True})

class ReviewsOnTop(unittest.TestCase):
    """RAD-2 review: a person's pull request that waits for my review waits for me (the Radar's top); a bot's, one with
    enough approvals without me, one waiting for its author and one I approved do not."""

    def test_reviews(self):
        from unittest import mock
        from mycenter.board import views
        pr = lambda k, cat, role: {"key": k, "url": "u" + k, "keys": [], "repo": "r", "project": "P", "branch": "b", "id": 1, "title": "t",
                                   "role": role, "src": "GH", "category": cat, "reasons": []}
        revs = [pr(c, c, "reviewer") for c in ("me", "bot", "team", "waiting_author", "done")]
        mine = [pr("mine-me", "me", "author"), pr("mine-review", "review", "author"), pr("mine-ready", "ready", "author")]
        with mock.patch.object(views.prs, "snapshot", return_value={"mine": mine, "reviews": revs}), \
             mock.patch.object(views.mail, "snapshot", return_value={"items": []}), \
             mock.patch.object(views.attention, "annotate", side_effect=lambda src, items: items):
            v = views.pr_view()
        self.assertEqual([p["key"] for p in v["reviews"] if p["needs_me"]], ["me"])
        self.assertEqual([p["key"] for p in v["mine"] if p["needs_me"]], ["mine-me", "mine-ready"])  # my_pr_ready: merging is my step


class ModelCheck(unittest.TestCase):
    """RAD-4, RAD-5: the rules pick the candidates, a cheap model says whether each wants something from me; once per
    change of the object, in the background; with the check off, not done yet or failing, the rules' verdict stands."""

    def setUp(self):
        import tempfile
        from unittest import mock
        from mycenter.board import checks
        self.c = checks
        checks.modelgate.ok()  # SEC-15: no pause left by another test
        self.p = [mock.patch.object(checks, "PATH", os.path.join(tempfile.mkdtemp(), "c.json")),
                  mock.patch.dict(checks._cache, {}, clear=True), mock.patch.dict(checks._pending, {}, clear=True),
                  mock.patch.dict(checks._state, {"loaded": True, "version": 0, "error": "", "cost": 0.0, "consent": "yes", "held": False})]
        for x in self.p:
            x.start()
        self.cfg = {"radar": {}}
        self.p.append(mock.patch.object(checks.config, "get", lambda: self.cfg))
        self.p[-1].start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_nothing_goes_without_the_users_yes(self):
        """SEC-4: other people's text goes to the model only after the user's yes on the board; until then the board
        asks, and the rules alone decide. Yes and no are kept in the board's state, not in the config."""
        from unittest import mock
        from mycenter.sessions import actions
        from mycenter.settings import confgate
        st = {}
        saved = mock.patch.multiple(actions, load_state=lambda: dict(st), update_state=lambda fn: fn(st))
        patched = mock.patch.object(confgate, "patch")
        with saved, patched as cfg_patch:
            self.c._state.update(consent=None, held=False)  # as a board that never asked
            self.c._cache["m:0|"] = {"wants": False, "why": "an ad", "at": time.time()}  # a verdict from before the question
            self.assertTrue(self.c.allows("m:0", "", {"kind": "mail"}))  # not used without a yes: the rules decide
            self.assertTrue(self.c.asking())  # and the bar asks at once, not only for a new candidate
            self.c._state["held"] = False
            about = {"kind": "mail", "from": "Ann", "title": "Lunch?", "text": "Can you review my doc?"}
            self.assertFalse(self.c.asking())
            self.assertIsNone(self.c.verdict("m:1", "", about))
            self.assertEqual(self.c._pending, {})  # not queued: nothing can go
            self.assertTrue(self.c.allows("m:1", "", about))  # the coarse filter's candidate stands
            self.assertTrue(self.c.asking())  # the bar asks
            self.assertEqual(self.c.run_once(lambda *a, **k: self.fail("asked the model")), 0)
            self.cfg = {"radar": {"check": False}}
            self.assertFalse(self.c.asking())  # switched off in Settings: nothing to ask
            self.cfg = {"radar": {}}
            self.assertEqual(self.c.answer(True), {"consent": "yes"})
            self.assertEqual(st, {"check_consent": "yes", "check_consent_by": {"claude": "yes"}})
            self.assertFalse(self.c.asking())
            self.c.verdict("m:1", "", about)
            self.assertIn("m:1|", self.c._pending)  # now it goes
            self.assertFalse(self.c.allows("m:0", "", {"kind": "mail"}))  # and the kept verdict counts again
            cfg_patch.assert_not_called()
            self.c._pending.clear()
            self.assertEqual(self.c.answer(False), {"consent": "no"})
            self.assertEqual(st, {"check_consent": "no", "check_consent_by": {"claude": "no"}})
            cfg_patch.assert_called_once()  # no switches the check off in the settings too
            self.assertEqual(cfg_patch.call_args.args[0], {"radar": {"check": False}})
            self.c._state["consent"] = None  # a new board reads the answer from its state
            self.assertEqual(self.c.consent(), "no")
            self.c.verdict("m:2", "", about)
            self.assertEqual(self.c._pending, {})
            self.assertTrue(self.c.asking())  # switched on again (here: still on): it asks again
        self.assertNotIn("consent", self.c.config.DEFAULTS["radar"])  # not a setting: no config tool can give it

    def test_queued_checked_kept(self):
        about = {"kind": "mail", "from": "Ann", "title": "Lunch?", "text": "Can you review my doc by Friday?"}
        self.assertIsNone(self.c.verdict("m:1", "", about))  # not checked yet: the rules' verdict stands
        self.assertTrue(self.c.allows("m:2", "", {"kind": "mail", "title": "Sale!", "text": "50% off"}))
        asked = []
        def ask(text, model, timeout, own_settings=True):
            asked.append((model, own_settings, "Can you review my doc" in text, "50% off" in text))
            return 'Sure: {"items": [{"id": 1, "wants": true, "new_task": true, "why": "review her doc by Friday"}, {"id": 2, "wants": false, "why": "an ad"}]}', 0.001
        self.assertEqual(self.c.run_once(ask), 2)
        self.assertEqual(asked, [("haiku", False, True, True)])
        self.c.page_lang("ru")
        self.assertIn("in Russian", self.c.prompt([{"kind": "mail"}], "Russian"))
        self.assertEqual(self.c.verdict("m:1", ""), {"wants": True, "why": "review her doc by Friday", "new_task": True})  # RAD-2 task_mail
        self.assertFalse(self.c.allows("m:2", "", {}))
        self.assertEqual(self.c.version(), 1)
        self.assertEqual(self.c.run_once(ask), 0)  # nothing new: no call
        self.assertEqual(len(asked), 1)
        self.assertIsNone(self.c.verdict("f:lists:a", "s2", about))  # news changes the signature: checked again
        self.assertEqual(list(self.c._pending), ["f:lists:a|s2"])

    def test_off_or_failing(self):
        self.cfg = {"radar": {"check": False}}
        self.assertIsNone(self.c.verdict("m:1", "", {"kind": "mail"}))
        self.assertEqual(self.c._pending, {})  # off: nothing is queued, nothing is asked
        self.cfg = {"radar": {"model": "sonnet"}}
        self.c.verdict("m:1", "", {"kind": "mail"})
        def boom(*a, **k):
            raise RuntimeError("no claude")
        self.assertEqual(self.c.run_once(boom), 0)
        self.assertEqual(self.c.error(), "no claude")
        self.assertIn("m:1|", self.c._pending)  # asked again on the next round
        self.assertTrue(self.c.allows("m:1", "", None))

    def test_the_board_follows_it(self):  # a candidate the model drops does not wait for me
        from unittest import mock
        from mycenter.board import views
        self.c._cache["m:1|"] = {"wants": False, "why": "a newsletter", "at": time.time()}
        mails = [{"id": "1", "subject": "News", "group": "me", "keys": [], "from": "x", "read": False},
                 {"id": "2", "subject": "Hi", "group": "me", "keys": [], "from": "y", "read": False}]
        with mock.patch.object(views.mail, "snapshot", return_value={"items": mails}):
            got = {m["id"]: (m["needs_me"], (m["checked"] or {}).get("why")) for m in views.mail_view()["items"]}
        self.assertEqual(got, {"1": (False, "a newsletter"), "2": (True, None)})
        self.c._cache["f:slack:l0:A|s"] = {"wants": False, "why": "thanks only", "at": time.time()}
        it = lambda i, **kw: {"id": i, "key": "ABC-1", "title": "t", "urgent": True, "sig": "s", "who": "Bob", "sub": "Bob: thanks", **kw}
        with mock.patch.object(views.attention, "annotate", side_effect=lambda src, items: items):
            out = {x["id"]: x["needs_me"] for x in views.feed_out("slack", {"items": [it("l0:A"), it("l0:B"), it("l0:C", opens=True)]})["items"]}
        self.assertEqual(out, {"l0:A": False, "l0:B": True, "l0:C": True})  # a task that only came to me is not asked about


if __name__ == "__main__":
    unittest.main()


class SeenLaterLinks(unittest.TestCase):
    """M-9 seen and later, M-10 links by hand: what the user's actions keep and how they change the turn."""

    def setUp(self):
        from mycenter.board import sessionops
        from mycenter.sessions import actions
        self.ops, self.actions = sessionops, actions
        actions.update_state(lambda st: [st.pop(k, None) for k in ("snooze", "dismissed", "tasks", "hidden_refs")])

    def st(self):
        return self.actions.load_state()

    def test_later_holds_until_the_time_or_a_new_word(self):  # M-9
        from mycenter.board.views import snoozed
        sz = {"until": 1000.0, "set_iso": "2026-01-01T10:00:00.000Z"}
        quiet, spoke = {"last_text_ts": "2026-01-01T09:00:00.000Z"}, {"last_text_ts": "2026-01-01T11:00:00.000Z"}
        self.assertTrue(snoozed(sz, quiet, 999))
        self.assertFalse(snoozed(sz, quiet, 1001))  # the time has come
        self.assertFalse(snoozed(sz, spoke, 999))   # Claude said something new after the snooze
        self.assertFalse(snoozed(None, quiet, 999))

    def test_an_ended_snooze_leaves_the_card(self):  # M-9: no "Wake up" for a snooze whose time came
        from mycenter.board.views import live_snooze
        sz = {"until": 1000.0, "set_iso": "2026-01-01T10:00:00.000Z"}
        quiet, spoke = {"last_text_ts": "2026-01-01T09:00:00.000Z"}, {"last_text_ts": "2026-01-01T11:00:00.000Z"}
        self.assertEqual(live_snooze(sz, quiet, 999), sz)
        self.assertIsNone(live_snooze(sz, quiet, 1001))
        self.assertIsNone(live_snooze(sz, spoke, 999))

    def test_later_is_kept_and_woken(self):  # M-9
        self.ops.snooze({"sid": "s1", "until": 2000})
        self.assertEqual(self.st()["snooze"]["s1"]["until"], 2000.0)
        self.ops.snooze({"sid": "s1"})
        self.assertNotIn("s1", self.st()["snooze"])

    def test_seen_is_kept_by_signature_and_forgotten_after_30_days(self):  # M-9
        import time
        self.actions.update_state(lambda st: st.setdefault("dismissed", {}).__setitem__("old", {"sig": "a", "ts": time.time() - 31 * 86400}))
        self.ops.dismiss({"id": "pr1", "sig": "v1"})
        d = self.st()["dismissed"]
        self.assertEqual(d["pr1"]["sig"], "v1")
        self.assertNotIn("old", d)
        self.ops.dismiss({"id": "pr1", "off": True})
        self.assertNotIn("pr1", self.st()["dismissed"])

    def test_link_by_hand_and_unlink(self):  # M-10
        from mycenter.board import base
        self.ops.link({"sid": "s1", "key": "abc-1"})
        self.ops.link({"sid": "s1", "key": "ABC-1"})  # once
        self.assertEqual(base.linked_keys(self.st()), {"s1": ["ABC-1"]})
        self.ops.link({"sid": "s1", "key": "ABC-1", "on": False})
        self.assertEqual(base.linked_keys(self.st()), {})
        with self.assertRaises(i18n.UserError):
            self.ops.link({"sid": "s1", "key": "not a key"})

    def test_a_mention_is_hidden_until_shown_again(self):  # M-10: one shown again, or all
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-2"})
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-2"})
        self.assertEqual(self.st()["hidden_refs"]["s1"], ["ABC-2"])
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-3"})
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-2", "show": True})
        self.assertEqual(self.st()["hidden_refs"]["s1"], ["ABC-3"])
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-3", "show": True})
        self.assertNotIn("s1", self.st()["hidden_refs"])
        self.ops.hide_ref({"sid": "s1", "ref": "ABC-2"})
        self.ops.hide_ref({"sid": "s1", "off": True})
        self.assertNotIn("s1", self.st()["hidden_refs"])


class SeenFromTheServer(unittest.TestCase):
    """RAD-14, M-9: the server says what is seen, for the Radar and the sessions' cards alike."""

    def test_seen(self):
        from unittest import mock
        from mycenter.board import views
        pr = {"key": "gh:o/r#1", "url": "u1", "keys": [], "repo": "r", "project": "o", "branch": "b", "id": 1, "title": "t", "role": "author",
              "src": "GH", "category": "me", "reasons": [], "updated": 100.0}
        st = {"dismissed": {"pr:gh:o/r#1": {"sig": "100"}, "m:x": {"sig": ""}, "f:slack:a": {"sig": "old"}}}
        with mock.patch.object(views.prs, "snapshot", return_value={"mine": [pr, {**pr, "key": "gh:o/r#2", "url": "u2"}], "reviews": []}), \
             mock.patch.object(views.mail, "snapshot", return_value={"items": [{"id": "x", "group": "cc", "keys": []}]}), \
             mock.patch.object(views.attention, "annotate", side_effect=lambda src, items: items), \
             mock.patch.object(views.actions, "load_state", return_value=st):
            self.assertEqual([p["seen"] for p in views.pr_view()["mine"]], [True, False])
            self.assertEqual([m["seen"] for m in views.mail_view()["items"]], [True])
            got = views.feed_out("slack", {"items": [{"id": "a", "sig": "old"}, {"id": "b", "sig": "s"}, {"id": "a2", "sig": "new"}]})["items"]
            self.assertEqual([x["seen"] for x in got], [True, False, False])


class ArchivePages(unittest.TestCase):
    """The archive: how many past sessions there are, and a page of them (the next hundred on demand)."""

    def test_total_and_page(self):
        from unittest import mock
        from mycenter.board import base, views
        from mycenter.sessions import core
        es = {f"s{i}": core.Entry(id=f"s{i}", n_prompts=1, last_ts=f"2026-11-{10 + i:02d}T10:00:00Z", title=f"t{i}") for i in range(5)}
        with mock.patch.dict(base.INDEX.entries, es, clear=True), mock.patch.object(views.actions, "load_state", return_value={}), \
             mock.patch.object(views, "_prs_by_url", return_value={}), mock.patch.object(views.core, "live_sessions", return_value=[]):
            r = views.archive_view("", 0, 2)
            self.assertEqual((r["total"], [x["id"] for x in r["items"]]), (5, ["s4", "s3"]))
            self.assertEqual([x["id"] for x in views.archive_view("", 2, 2)["items"]], ["s2", "s1"])
            self.assertEqual(views.archive_view("t1", 0, 100)["total"], 1)


class Later(unittest.TestCase):
    """RAD-7 "Later": a row put off until a time, or brought back; old marks go."""

    def test_put_off_and_back(self):
        from unittest import mock
        from mycenter.board import sessionops
        st = {"later": {"old": {"sig": "", "until": time.time() - 2 * 86400}}}
        with mock.patch.object(sessionops.actions, "update_state", lambda f: f(st)):
            sessionops.later({"id": "pr:a", "sig": "5", "until": 123.0})
            self.assertEqual(st["later"], {"pr:a": {"sig": "5", "until": 123.0}})
            sessionops.later({"id": "pr:a", "off": True})
            self.assertEqual(st["later"], {})


class Marks(unittest.TestCase):
    """#828: what the user marks is kept as exactly as it is compared."""

    def test_a_long_id_is_seen_and_put_off(self):
        """An item's id and signature are kept whole (a deep Jenkins job's is long), so Seen and Later hold for it;
        past MARK_MAX they are refused, not cut."""
        from unittest import mock
        from mycenter.board import radar, sessionops
        from mycenter.settings import i18n
        ref, sig = "f:builds:" + "folder/" * 80 + "job", "s" * 300
        st = {}
        with mock.patch.object(sessionops.actions, "update_state", lambda f: f(st)):
            sessionops.dismiss({"id": ref, "sig": sig})
            sessionops.later({"id": ref, "sig": sig, "until": time.time() + 60})
            with self.assertRaises(i18n.UserError):
                sessionops.dismiss({"id": "x" * (sessionops.MARK_MAX + 1)})
        self.assertTrue(radar.is_seen({"ref": ref, "sig": sig}, st["dismissed"]))
        self.assertTrue(radar.is_later({"ref": ref, "sig": sig}, st["later"], time.time()))
        self.assertFalse(radar.is_seen({"ref": ref, "sig": sig + "2"}, st["dismissed"]), "changed: not seen")

    def test_a_snooze_set_after_the_words_in_the_same_second_holds(self):
        """A snooze set at .800 after words at .700 of the same second holds: its time is kept to the millisecond."""
        from unittest import mock
        from mycenter.board import radar, sessionops, views
        st, t = {}, 1767261600.8  # 2026-01-01T10:00:00.800Z
        with mock.patch.object(sessionops.actions, "update_state", lambda f: f(st)), mock.patch.object(sessionops.time, "time", return_value=t):
            sessionops.snooze({"sid": "s", "until": t + 3600})
        sz = st["snooze"]["s"]
        self.assertEqual(sz["set_iso"], "2026-01-01T10:00:00.800Z")
        self.assertTrue(views.snoozed(sz, {"last_text_ts": "2026-01-01T10:00:00.700Z"}, t + 1))
        self.assertFalse(views.snoozed(sz, {"last_text_ts": "2026-01-01T10:00:00.900Z"}, t + 1), "words after it end it")
        recaps = mock.Mock(**{"asks_me_since.return_value": t - 0.1, "in_work.return_value": True})
        self.assertFalse(radar.work_of(recaps, st["snooze"], t + 1)("s"), "snoozed: out of Your turn")
        recaps.asks_me_since.return_value = t + 0.1
        self.assertTrue(radar.work_of(recaps, st["snooze"], t + 1)("s"), "a recap after it ends it")

    def test_two_meetings_at_one_time_are_two(self):
        """#828: two Syncs at ten in one calendar are two; another calendar's copy of one is dropped, unless its
        organizer or join link tells it apart."""
        from mycenter.sources import meetings
        ev = lambda i, org, join: {"id": i, "subject": "Sync", "start": "2026-01-01T10:00:00Z", "organizer": org, "join": join}
        a, b = ev("1", "Ann", "https://meet/a"), ev("2", "Bob", "https://meet/b")
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [a, b]})], ["1", "2"])
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [a, b], "ical": [ev("3", "Ann", "https://meet/a"), ev("4", "", "")]})],
                         ["1", "2"], "copies: dropped (one with nothing to tell it apart too)")
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [a], "ical": [ev("5", "Cat", "https://meet/c")]})], ["1", "5"])
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [a], "ical": [ev("7", "Ann", "https://meet/z")]})], ["1", "7"], "another link")
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [ev("8", "", ""), ev("9", "", "")]})], ["8", "9"], "one calendar's own")
        self.assertEqual([x["id"] for x in meetings.merged({"ex": [a], "ical": [{**a, "id": "6", "subject": " sync "}]})], ["1"])

    def test_a_reminder_of_zero_is_at_the_start(self):
        """calendar.remind_minutes 0: a meeting comes at its start, not ten minutes before; none: ten."""
        from mycenter.board import radar
        iso = lambda x: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(x))
        now = time.time()
        ev = {"start": iso(now + 300), "end": iso(now + 3600)}
        self.assertEqual(radar.meetings({"enabled": True, "remind": 0, "events": [ev]}, now), [])
        self.assertEqual(len(radar.meetings({"enabled": True, "remind": None, "events": [ev]}, now)), 1)
        self.assertEqual(len(radar.meetings({"enabled": True, "remind": 0, "events": [ev]}, now + 300)), 1)
        from unittest import mock
        from mycenter.sources import meetings
        for rl, want in (({"remind_minutes": 0}, 0), ({"remind_minutes": None}, 10), ({}, 10), ({"remind_minutes": 5}, 5)):
            with mock.patch.object(meetings, "rules", return_value=rl), mock.patch.object(meetings, "enabled", return_value=True):
                self.assertEqual(meetings.snapshot()["remind"], want, rl)


class ConfigureModel(unittest.TestCase):
    """CFG-11: the configure session runs on configure_model; an empty value leaves the default model."""

    def launched_with(self, cfg):
        from unittest import mock
        from mycenter.board import configure
        with mock.patch.object(configure.config, "get", return_value=cfg), \
             mock.patch.object(configure.actions, "launch", return_value=None) as launch:
            configure.configure_session("hide the noise", "", "en")
        return launch.call_args.kwargs["model"]

    def test_in_the_boards_data_folder(self):  # CFG-13: a folder that stays the same across versions
        from unittest import mock
        from mycenter.board import configure
        with mock.patch.object(configure.actions, "launch", return_value=None) as launch:
            configure.configure_session("why is it here", "", "en")
        self.assertEqual(launch.call_args.args[0], config.DATA)

    def test_own_model(self):
        self.assertEqual(self.launched_with({**config.DEFAULTS}), "sonnet")
        self.assertEqual(self.launched_with({**config.DEFAULTS, "configure_model": "haiku"}), "haiku")
        self.assertIsNone(self.launched_with({**config.DEFAULTS, "configure_model": ""}))


class ArchiveTree(unittest.TestCase):
    """CARD-9: an archive card shows its objects like a live card does: the server sends a closed session's tree too."""

    def test_a_closed_sessions_tree(self):
        from unittest import mock
        from mycenter.board import base, views
        from mycenter.sessions import core
        pr = "https://github.com/o/r/pull/7"
        e = core.Entry(id="old", n_prompts=3, last_ts="2026-11-01T10:00:00Z", title="fix login", branch="feat/ABC-2-login",
                       first_prompt="go", keys=["ABC-2", "ABC-3", "ABC-4"], prs=[pr], pr_links=[pr],
                       tc=["https://tc.example.com/build/5"])
        st = {"tasks": {"ABC-1": ["old"]}, "hidden_refs": {"old": ["ABC-4"]}}
        with mock.patch.dict(base.INDEX.entries, {"old": e}, clear=True), \
             mock.patch.object(views.actions, "load_state", return_value=st), \
             mock.patch.object(views, "_prs_by_url", return_value={}):
            (row,) = views.archive("", set())
        shape = lambda ns: [(n["kind"], n["ref"], shape(n["children"])) for n in ns]  # noqa: E731
        self.assertEqual(shape(row["tree"]["roots"]), [("task", "ABC-1", []),  # linked by hand
                                                       ("task", "ABC-2", [("branch", "feat/ABC-2-login", [("pr", pr, [])])])])  # named, its branch, the PR it made
        self.assertEqual({k: [n["ref"] for n in v] for k, v in row["tree"]["groups"].items()},
                         {"owned": [], "mention": ["ABC-3", "https://tc.example.com/build/5"], "hidden": ["ABC-4"]})

    def test_archive_rows_say_better_handed_over(self):
        """W-10, CARD-3 (#496): an archive row of a Claude session says whether it is better handed over (old, or its
        context half full); a Codex one never is (CX-13)."""
        from unittest import mock
        from mycenter.board import base, views
        from mycenter.sessions import core
        old, now = "2020-01-01T10:00:00Z", core.time.strftime("%Y-%m-%dT%H:%M:%SZ", core.time.gmtime())
        es = {"old": core.Entry(id="old", n_prompts=3, last_ts=old), "new": core.Entry(id="new", n_prompts=3, last_ts=now),
              "full": core.Entry(id="full", n_prompts=3, last_ts=now, ctx=900000), "cx": core.Entry(id="cx", n_prompts=3, last_ts=old, agent="codex")}
        with mock.patch.dict(base.INDEX.entries, es, clear=True), mock.patch.object(views.actions, "load_state", return_value={}), \
             mock.patch.object(views, "_prs_by_url", return_value={}):
            got = {r["id"]: r["handover"] for r in views.archive("", set())}
        self.assertEqual(got, {"old": True, "new": False, "full": True, "cx": False})

    def test_a_whole_session_handoff(self):
        """W-10 (#496): handed over whole, the draft is where the session stopped, without passages for a key, and the
        fork is asked for the session's whole work, not an object's."""
        import tempfile
        from mycenter.sessions import handoff
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write('{"type": "user", "message": {"content": "work on ABC-1 please"}}\n')
        draft = handoff.excerpts(f.name, "", "Pay retry", "Stopped at the retry test.", "en")
        self.assertIn("Pay retry", draft)
        self.assertIn("Stopped at the retry test.", draft)
        self.assertNotIn("ABC-1", draft)
        self.assertIn("carry on this session's work", handoff.prompt("", "en"))
        self.assertIn("ABC-1", handoff.prompt("ABC-1", "en"))


class Poll(unittest.TestCase):
    """SPD-6b (#613): the poll leaves out a session's whole text and a recap's steps; the server answers for them."""

    def st(self):
        return {"live": [{"name": "A", "entry": {"id": "s1", "title": "Pay", "turns": [1, 2], "search": "kafka offsets rebalance"}},
                         {"name": "B", "entry": {"id": "s2", "title": "Docs"}}],
                "recaps": [{"sid": "s1", "name": "A", "task": "Pay", "done": "d", "earlier": [{"at": 1, "done": "migrated ledger"}]},
                           {"sid": "s2", "name": "B", "task": "Docs", "done": "e", "earlier": []}], "now": 1}

    def test_poll_and_answers(self):
        from mycenter.board import views
        st = self.st()
        p = views.poll(st)
        self.assertEqual(set(p["live"][0]["entry"]), {"id", "title"})
        self.assertEqual([r.get("n_earlier") for r in p["recaps"]], [1, 0])
        self.assertFalse(any("earlier" in r for r in p["recaps"]))
        self.assertIn("search", st["live"][0]["entry"], "the full state is not touched")
        self.assertEqual(views.match("KAFKA rebalance", st), {"live": ["s1"], "recaps": []})
        self.assertEqual(views.match("ledger", st), {"live": [], "recaps": ["s1"]})
        self.assertEqual(views.match("", st), {"live": [], "recaps": []})
        self.assertEqual(views.recap_steps("s1", st), {"earlier": [{"at": 1, "done": "migrated ledger"}]})
        self.assertEqual(views.recap_steps("nope", st), {"earlier": []})
