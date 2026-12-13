"""The CI layer: a build in one form (CI-1..CI-3) and whose it is, whether it waits for me (CI-4..CI-8), approving (CI-10)."""
import unittest

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.rules import builds as rules
from mycenter.sources import ci
from mycenter.sources.ci import teamcity

ME = rules.me_names("you", ["you.too@example.invalid"])


def b(**kw):
    base = dict(src="teamcity", conn="tc", id="10", conf="Acme_Build", conf_name="Build", branch="PAY-1-fix", state="failed")
    base.update(kw)
    return ci.build(**base)


class Contract(unittest.TestCase):
    def test_a_build_has_one_form_and_one_set_of_states(self):  # CI-1, CI-3
        x = b()
        for k in ("src", "conn", "id", "conf", "conf_name", "project", "branch", "default_branch", "url", "state",
                  "started_by", "authors", "prev"):
            self.assertIn(k, x)
        with self.assertRaises(ValueError):
            b(state="SUCCESS")

    def test_an_adapter_declares_what_it_can(self):  # CI-2
        self.assertLessEqual(ci.REQUIRED, teamcity.ADAPTER.capabilities)
        self.assertLessEqual(teamcity.ADAPTER.capabilities, ci.REQUIRED | ci.OPTIONAL)
        self.assertIs(ci.ADAPTERS["teamcity"], teamcity.ADAPTER)

    def test_teamcity_states_map_to_the_common_set(self):  # CI-3
        s = teamcity.state_of
        self.assertEqual(s({"state": "queued"}), "queued")
        self.assertEqual(s({"state": "running", "status": "FAILURE"}), "running")
        self.assertEqual(s({"state": "finished", "status": "SUCCESS"}), "passed")
        self.assertEqual(s({"state": "finished", "status": "FAILURE"}), "failed")
        self.assertEqual(s({"state": "finished", "status": "ERROR"}), "failed")
        self.assertEqual(s({"state": "finished", "status": "UNKNOWN"}), "canceled")

    def test_teamcity_reads_who_and_where(self):  # CI-1
        x = teamcity.to_build({"id": 7, "buildTypeId": "A_B", "state": "finished", "status": "FAILURE", "branchName": "main",
                               "defaultBranch": True, "startDate": "20261213T114900+0000", "triggered": {"user": {"username": "maya"}},
                               "lastChanges": {"change": [{"username": "you"}, {"username": "leo", "user": {"username": "leo.t"}}]},
                               "buildType": {"name": "B", "projectName": "Acme / P"}}, "tc")
        self.assertEqual((x["state"], x["branch"], x["default_branch"], x["started_by"]), ("failed", "main", True, "maya"))
        self.assertEqual(x["authors"], ["you", "leo.t", "leo"])
        self.assertEqual(x["started"], "2026-12-13T11:49:00+00:00")


class Whose(unittest.TestCase):
    def test_who_i_am(self):  # CI-4
        self.assertEqual(ME, {"you", "you.too@example.invalid", "you.too"})

    def test_mine_by_start_branch_or_commit(self):  # CI-5
        self.assertEqual(rules.mine(b(started_by="you"), ME), "started")
        self.assertEqual(rules.mine(b(), ME, ["PAY-1-fix"]), "branch")
        self.assertEqual(rules.mine(b(authors=["you.too"]), ME), "commit")
        self.assertIsNone(rules.mine(b(started_by="maya", authors=["maya"]), ME, ["PAY-2"]))
        # a shared branch is not mine because a session of mine is on it: only my start or my commit
        self.assertIsNone(rules.mine(b(branch="main", default_branch=True), ME, ["main"]))
        self.assertIsNone(rules.mine(b(branch="release-3.2"), ME, ["release-3.2"], ["release-*"]))


class Waits(unittest.TestCase):
    def test_red_on_my_branch_waits_always(self):  # CI-6
        v = rules.verdict(b(prev="failed"), ME, ["PAY-1-fix"])
        self.assertEqual((v["turn"], v["reasons"][0]["code"]), ("mine", "ci_failed"))

    def test_red_on_a_shared_branch_waits_only_when_i_broke_it(self):  # CI-6
        main = dict(branch="main", default_branch=True, authors=["you"])
        self.assertEqual(rules.verdict(b(prev="passed", **main), ME)["turn"], "mine")
        self.assertEqual(rules.verdict(b(prev=None, **main), ME)["turn"], "mine")
        v = rules.verdict(b(prev="failed", **main), ME)
        self.assertEqual((v["turn"], v["reasons"][0]["code"]), ("nobody", "ci_red_before"))
        rel = dict(branch="release-3.2", authors=["you"], prev="failed")
        self.assertEqual(rules.verdict(b(**rel), ME, (), ["release-*"])["turn"], "nobody")
        self.assertEqual(rules.verdict(b(**rel), ME)["turn"], "mine")  # not named shared: a person's branch

    def test_running_waits_for_the_machine(self):  # CI-8
        for st in ("queued", "running"):
            self.assertEqual(rules.verdict(b(state=st, started_by="you"), ME)["turn"], "machine")
        self.assertEqual(rules.verdict(b(state="passed", started_by="you"), ME)["turn"], "nobody")
        self.assertEqual(rules.verdict(b(state="canceled", started_by="you"), ME)["turn"], "nobody")

    def test_not_mine_asks_nothing(self):  # CI-5
        self.assertEqual(rules.verdict(b(started_by="maya"), ME)["turn"], "nobody")

    def test_the_newest_build_of_a_configuration_and_branch_with_the_one_before(self):  # CI-6
        got = rules.latest([b(id="9", state="passed"), b(id="12"), b(id="12"), b(id="3", branch="other")])
        top = next(x for x in got if x["branch"] == "PAY-1-fix")
        self.assertEqual((top["id"], top["prev"]), ("12", "passed"))
        self.assertEqual(len(got), 2)


class Feed(unittest.TestCase):
    def test_one_row_per_configuration_and_branch_by_its_verdict(self):  # CI-6, CI-8
        from mycenter.sources import builds
        now = 1_800_000_000
        iso = "2027-01-15T08:00:00+00:00"
        items = builds.items_of([b(id="2", finished=iso, started_by="you"), b(id="1", finished=iso, state="passed"),
                                 b(id="5", conf="Acme_IT", conf_name="IT", state="running", started=iso, started_by="you"),
                                 b(id="6", conf="Acme_X", started_by="maya", finished=iso)], ME, [], [], now)
        self.assertEqual([(i["title"], i["group"], i["urgent"]) for i in items], [("Build", "me", True), ("IT", "machine", False)])
        self.assertEqual(items[0]["kind"], "build")
        self.assertEqual(items[0]["key"], "PAY-1")
        main = builds.items_of([b(id="3", branch="main", default_branch=True, authors=["you"], finished=iso)], ME, [], [], now)
        self.assertEqual((main[0]["key"], main[0]["title"], main[0]["why"]["shared"]), (None, "Build · main", True))
        old = builds.items_of([b(finished="2020-01-01T00:00:00+00:00", started_by="you")], ME, [], [], now)
        self.assertEqual(old, [])


class Decide(unittest.TestCase):
    """CI-7: a decision I can make waits for me, whoever's build it is; CI-10: it is made only by the user's confirmed
    click on the board, never by a session's tool."""

    def can(self, yes=True, **kw):
        return b(state="decide", branch="main", default_branch=True, queued="2027-01-15T08:00:00+00:00",
                 decision={"kind": "approve", "what": "staging", "can": yes}, **kw)

    def test_a_decision_i_can_make_waits_for_me_whoever_started_it(self):  # CI-7
        v = rules.verdict(self.can(started_by="maya"), ME)
        self.assertEqual((v["turn"], v["why"], v["reasons"][0]["code"], v["reasons"][0]["what"]), ("mine", "decide", "ci_decide", "staging"))

    def test_another_ones_decision_is_not_mine(self):  # CI-7, CI-8
        self.assertEqual(rules.verdict(self.can(False, started_by="you"), ME)["turn"], "machine")
        self.assertEqual(builds_items([self.can(False, started_by="maya")]), [])

    def test_the_row_waits_for_me_and_goes_when_the_decision_is_made(self):  # CI-7, CI-8
        it = builds_items([self.can(started_by="maya")])[0]
        self.assertEqual((it["group"], it["state"], it["decision"]["what"]), ("me", "decide", "staging"))
        made = builds_items([self.can(started_by="maya"), b(id="11", state="running", branch="main", default_branch=True,
                                                            started_by="maya", started="2027-01-15T08:01:00+00:00")])
        self.assertEqual(made, [])  # another approver let it go: not mine any more, no row, no news
        self.assertTrue(it["carry"])
        run = builds_items([b(state="running", started_by="you", started="2027-01-15T08:01:00+00:00")])[0]
        self.assertFalse(run["carry"], "what waits for the machine is no question on a session's card")

    def test_approving_takes_the_row_the_user_saw_and_only_it(self):  # CI-10
        from unittest import mock
        from mycenter.sources import builds
        conn = {"url": "https://tc.example.com"}
        cid = __import__("mycenter.settings.config", fromlist=["x"]).instance_id("teamcity", conn)
        sent = []
        with mock.patch.object(builds, "connections", lambda: [("teamcity", conn)]), \
                mock.patch.object(teamcity.ADAPTER, "builds", lambda c, br: {"me": "you", "builds": [self.can(conn=cid, id="77")]}), \
                mock.patch.object(teamcity.ADAPTER, "approve", lambda c, i: sent.append(i)), \
                mock.patch.object(builds.time, "time", lambda: 1_800_000_000), mock.patch.object(builds, "refresh_soon", lambda: None):
            builds.poll()
            it = builds.snapshot()["items"][0]
            self.assertIn("error", builds.approve(it["id"], "76"))  # a newer build than the one seen: not approved unseen
            self.assertIn("error", builds.approve(it["id"] + "x", "77"))
            self.assertEqual(sent, [])
            self.assertEqual(builds.approve(it["id"], "77"), {"ok": True})
            self.assertEqual(sent, ["77"])
            self.assertEqual(builds.snapshot()["items"][0]["group"], "machine")
            self.assertIn("error", builds.approve(it["id"], "77"))  # once

    def test_no_session_tool_starts_approves_or_cancels_a_build(self):  # CI-10
        import json, os
        from mycenter.board import cfgtools
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        names = [t["name"] for t in cfgtools.tools()]
        for f in ("mcp/config_tools.json",):
            with open(os.path.join(root, f), encoding="utf-8") as fh:
                names += [t["name"] for t in json.load(fh)]
        for d, _, fs in os.walk(os.path.join(root, "mcp")):
            for f in fs:
                if f.endswith((".py", ".js", ".mjs")):
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        self.assertNotIn("/api/builds/", fh.read(), f)
        self.assertFalse([n for n in names if any(w in n.lower() for w in ("approve", "build", "cancel", "rerun", "re_run"))], names)


def builds_items(bs):
    from mycenter.sources import builds
    return builds.items_of(bs, ME, [], [], 1_800_000_000)


class Settings(unittest.TestCase):
    """CI-13: a CI is a source kind: its fields are in the reference and the form, checked, and found for Claude."""

    def test_the_fields_are_in_the_reference(self):
        from mycenter.settings import reference
        for f in ("me", "me_emails", "shared_branches"):
            self.assertIn(f"teamcity[].{f}", reference.entries())

    def test_a_wrong_value_is_named(self):
        from mycenter.settings import confgate
        got = confgate.validate({"teamcity": [{"url": "https://tc.example.com", "me": 5, "me_emails": "a@b", "shared_branches": ["release-*"]}]})
        paths = {p["path"] for p in got}
        self.assertIn("teamcity[0].me", paths)
        self.assertIn("teamcity[0].me_emails", paths)
        self.assertNotIn("teamcity[0].shared_branches", paths)

    def test_discover_offers_my_git_emails(self):
        import subprocess
        from unittest import mock
        from mycenter.board import configure

        def run(cmd, **kw):
            out = "Me@Example.invalid\n" if cmd[:3] == ["/usr/bin/git", "config", "--global"] else ""
            return subprocess.CompletedProcess(cmd, 0 if out else 1, out, "")
        with mock.patch("shutil.which", lambda n: "/usr/bin/git" if n == "git" else None), mock.patch.object(configure.subprocess, "run", run):
            self.assertEqual(configure.discover()["git_emails"], ["me@example.invalid"])

    def test_the_feed_reads_them(self):
        from unittest import mock
        from mycenter.sources import builds
        conn = {"url": "https://tc.example.com", "me": "you", "me_emails": ["y@example.invalid"], "shared_branches": ["release-*"]}
        rel = b(branch="release-3.2", authors=["y"], prev="failed", finished="2027-01-15T08:00:00+00:00")
        with mock.patch.object(builds, "connections", lambda: [("teamcity", conn)]), \
                mock.patch.object(teamcity.ADAPTER, "builds", lambda c, br: {"me": c["me"], "builds": [rel]}), \
                mock.patch.object(builds.time, "time", lambda: 1_800_000_000):
            builds.poll()
        it = builds.snapshot()["items"][0]
        self.assertEqual((it["why"]["mine"], it["why"]["shared"], it["group"]), ("commit", True, "done"))


if __name__ == "__main__":
    unittest.main()
