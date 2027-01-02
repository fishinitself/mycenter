"""The CI layer: a build in one form (CI-1..CI-3) and whose it is, whether it waits for me (CI-4..CI-8), approving (CI-10)."""
import json, subprocess, unittest

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.rules import builds as rules
from mycenter.sources import ci
from mycenter.sources.ci import github, gitlab, jenkins, teamcity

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


    def test_teamcity_reads_the_branches_at_once_in_their_order(self):  # CI-15 (#575)
        import threading, time, urllib.parse
        from unittest import mock
        from mycenter.services import connections
        lock, now, peak = threading.Lock(), [0], [0]

        def api(conf, path):
            with lock:
                now[0] += 1
                peak[0] = max(peak[0], now[0])
            time.sleep(0.05)
            with lock:
                now[0] -= 1
            q = urllib.parse.unquote(path)
            br = q.split("branch:(name:")[1].split(")")[0] if "branch:(name:" in q else None
            if not br:
                return "{}"
            return json.dumps({"build": [{"id": int(br[1:]), "buildTypeId": "C" + br, "state": "finished", "status": "SUCCESS",
                                          "branchName": br, "buildType": {"name": br, "projectName": "P"}}]})
        branches = ["b%d" % i for i in range(10)]
        with mock.patch.object(connections.teamcity, "api", api):
            got = teamcity.ADAPTER.builds({"me": "you"}, branches)
        self.assertEqual([b["branch"] for b in got["builds"] if b["branch"]][:10], branches)  # the order of a loop
        self.assertTrue(1 < peak[0] <= ci.WORKERS, peak[0])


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
    def test_times_in_utc_with_a_z_are_read(self):  # Python 3.9's fromisoformat reads no "Z": a build seemed ancient
        from mycenter.sources import builds
        for t in ("2027-01-15T08:00:00Z", "2027-01-15T08:00:00.000Z", "2027-01-15T08:00:00.026123Z", "2027-01-15T08:00:00+00:00"):
            self.assertAlmostEqual(builds._epoch(t), 1800000000.0, delta=86400 * 400, msg=t)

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

    def test_approving_takes_the_row_the_user_saw_and_only_it(self):  # CI-10, SEC-11
        from unittest import mock
        from mycenter.sources import builds
        conn = {"url": "https://tc.example.com"}
        cid = __import__("mycenter.settings.config", fromlist=["x"]).instance_id("teamcity", conn)
        sent = []
        with mock.patch.object(builds, "connections", lambda: [("teamcity", conn)]), \
                mock.patch.object(teamcity.ADAPTER, "builds", lambda c, br, rp=None: {"me": "you", "builds": [self.can(conn=cid, id="77")]}), \
                mock.patch.object(teamcity.ADAPTER, "approve", lambda c, i, p="": sent.append(i)), \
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


class GitHubActions(unittest.TestCase):
    """CI-1..CI-3, CI-7, CI-10 for GitHub Actions: a run is a build, a waiting deployment I may approve is a decision."""

    def run_(self, **kw):
        r = {"id": 5, "name": "Build", "path": ".github/workflows/build.yml", "head_branch": "PAY-1-fix", "status": "completed",
             "conclusion": "failure", "event": "push", "html_url": "https://github.com/acme/app/actions/runs/5",
             "run_started_at": "2027-01-15T08:00:00Z", "created_at": "2027-01-15T08:00:00Z", "updated_at": "2027-01-15T08:02:00Z",
             "actor": {"login": "you"}, "triggering_actor": {"login": "you"},
             "head_commit": {"author": {"email": "1000001+you@users.noreply.github.com", "name": "You Me"}}}
        r.update(kw)
        return r

    def test_states_map_to_the_common_set(self):  # CI-3
        s = github.state_of
        self.assertEqual([s({"status": x}) for x in ("queued", "in_progress", "waiting")], ["queued", "running", "queued"])
        self.assertEqual([s({"status": "completed", "conclusion": c}) for c in ("success", "failure", "timed_out", "cancelled", "skipped")],
                         ["passed", "failed", "failed", "canceled", "passed"])

    def test_a_run_is_a_build(self):  # CI-1
        x = github.to_build(self.run_(), "github", "acme/app", "main")
        self.assertEqual((x["conf"], x["conf_name"], x["project"], x["state"], x["started_by"], x["default_branch"]),
                         ("acme/app/build.yml", "Build", "acme/app", "failed", "you", False))
        self.assertIn("you", x["authors"])  # a noreply mail names the login (CI-5)
        self.assertEqual(github.runs({"workflow_runs": [self.run_(event="pull_request"), self.run_()]}), [self.run_()])  # a pull request's runs are its checks

    def feed(self, answers, repos=(("acme/app", "PAY-1-fix"),)):
        from unittest import mock
        from mycenter.services import connections

        def rest(path, jq=None, timeout=60, conf=None):
            for k, v in answers.items():
                if path.startswith(k):
                    return json.dumps(v)
            return json.dumps({"workflow_runs": []})
        with mock.patch.object(connections.github, "rest", rest), mock.patch.object(connections.github, "cli", lambda conf=None: "gh"):
            return github.ADAPTER.builds({"cli": "gh"}, [], list(repos))

    def test_a_waiting_deployment_i_may_approve_is_a_decision(self):  # CI-7
        wait = self.run_(id=9, name="Deploy", path=".github/workflows/deploy.yml", head_branch="main", status="waiting",
                         conclusion=None, event="workflow_dispatch")
        got = self.feed({"user": {"login": "you"}, "repos/acme/app/actions/runs?status=waiting": {"workflow_runs": [wait]},
                         "repos/acme/app/actions/runs/9/pending_deployments": [{"environment": {"id": 3, "name": "staging"},
                                                                                "current_user_can_approve": True}],
                         "repos/acme/app?": {}, "repos/acme/app": {"default_branch": "main"}})
        d = next(b for b in got["builds"] if b["id"] == "9")
        self.assertEqual((d["state"], d["decision"], d["default_branch"]), ("decide", {"kind": "approve", "what": "staging", "can": True}, True))
        self.assertEqual(rules.verdict(d, ME)["turn"], "mine")

    def test_one_repository_i_cannot_read_is_not_all(self):  # SRC-10
        from unittest import mock
        from mycenter.services import connections

        def rest(path, jq=None, timeout=60, conf=None):
            if path.startswith("repos/acme/closed"):
                raise RuntimeError("gh: HTTP 404")
            return json.dumps({"login": "you"} if path == "user" else {"workflow_runs": [self.run_()]} if "actor=" in path else {})
        with mock.patch.object(connections.github, "rest", rest), mock.patch.object(connections.github, "cli", lambda conf=None: "gh"):
            got = github.ADAPTER.builds({"cli": "gh"}, [], [("acme/closed", "x"), ("acme/app", "PAY-1-fix")])
            self.assertEqual([b["project"] for b in got["builds"]], ["acme/app"])
            with self.assertRaises(RuntimeError):
                github.ADAPTER.builds({"cli": "gh"}, [], [("acme/closed", "x")])

    def test_no_repository_of_mine_no_request(self):  # bounded: nothing to read, nothing read
        self.assertEqual(self.feed({}, repos=()), {"me": "", "builds": []})

    def test_repositories_are_read_at_once_in_their_order(self):  # CI-15 (#575)
        import threading, time
        from unittest import mock
        from mycenter.services import connections
        lock, now, peak = threading.Lock(), [0], [0]

        def rest(path, jq=None, timeout=60, conf=None):
            with lock:
                now[0] += 1
                peak[0] = max(peak[0], now[0])
            time.sleep(0.05)
            with lock:
                now[0] -= 1
            if path == "user":
                return json.dumps({"login": "you"})
            repo = path.split("/")[1] + "/" + path.split("/")[2] if path.startswith("repos/") else ""
            return json.dumps({"workflow_runs": [self.run_(id=int(repo.split("r")[-1]), head_branch="b")]} if "branch=" in path else {})
        repos = [("acme/r%d" % i, "b") for i in range(github.MAX_REPOS)]
        with mock.patch.object(connections.github, "rest", rest), mock.patch.object(connections.github, "cli", lambda conf=None: "gh"):
            got = github.ADAPTER.builds({"cli": "gh"}, [], repos)
        self.assertEqual([b["project"] for b in got["builds"]], [r for r, _ in repos])  # the order of a loop
        self.assertTrue(1 < peak[0] <= ci.WORKERS, peak[0])

    def test_approving_reads_the_run_again_and_approves_only_what_i_may(self):  # CI-10
        from unittest import mock
        from mycenter.services import connections
        sent = []
        pend = [{"environment": {"id": 3, "name": "staging"}, "current_user_can_approve": True},
                {"environment": {"id": 4, "name": "prod"}, "current_user_can_approve": False}]
        with mock.patch.object(connections.github, "rest", lambda path, jq=None, timeout=60, conf=None: json.dumps(pend)), \
                mock.patch.object(connections.github, "post", lambda path, fields=(), typed=(), timeout=30, conf=None: sent.append((path, list(typed)))):
            github.ADAPTER.approve({"cli": "gh"}, "9", "acme/app")
        self.assertEqual(sent, [("repos/acme/app/actions/runs/9/pending_deployments", ["environment_ids[]=3"])])
        with mock.patch.object(connections.github, "rest", lambda path, jq=None, timeout=60, conf=None: "[]"):
            with self.assertRaises(RuntimeError):
                github.ADAPTER.approve({"cli": "gh"}, "9", "acme/app")


class GhEscapes(unittest.TestCase):
    """CI-11 (#532): gh 2.108 prints a job's log (colours: escape sequences) only with --allow-escape-sequences, which
    older gh does not know: the board asks again with it only when gh names it."""

    def calls(self, answers):
        from unittest import mock
        from mycenter.services import connections
        seen, it = [], iter(answers)

        def run(cmd, **kw):
            seen.append(cmd[1:])
            code, out, err = next(it)
            return mock.Mock(returncode=code, stdout=out, stderr=err)
        with mock.patch.object(subprocess, "run", run):
            try:
                out = connections.github.run(["api", "repos/o/r/actions/jobs/1/logs"], conf={"cli": "gh"})
            except RuntimeError as e:
                out = "error: " + str(e)
        return seen, out

    def test_asks_again_with_the_flag(self):
        seen, out = self.calls([(1, "", "the response contains terminal escape sequences; pass --allow-escape-sequences"),
                                (0, "\x1b[31mred\x1b[0m", "")])
        self.assertEqual(seen, [["api", "repos/o/r/actions/jobs/1/logs"], ["api", "repos/o/r/actions/jobs/1/logs", "--allow-escape-sequences"]])
        self.assertEqual(out, "\x1b[31mred\x1b[0m")

    def test_an_old_gh_is_asked_once(self):
        seen, out = self.calls([(0, "log", "")])
        self.assertEqual((len(seen), out), (1, "log"))

    def test_another_error_is_not_asked_again(self):
        seen, out = self.calls([(1, "", "HTTP 404: Not Found")])
        self.assertEqual((len(seen), out), (1, "error: gh: HTTP 404: Not Found"))


class GitLabCI(unittest.TestCase):
    """CI-1..CI-3, CI-5, CI-7, CI-10 for GitLab CI: a pipeline is a build, one stopped at a manual job is a decision."""
    P = "acme/platform/infra"

    def pipe(self, **kw):
        p = {"id": 7, "iid": 3, "project_id": 77, "sha": "ab12", "ref": "OPS-1-fix", "status": "failed", "source": "push",
             "name": None, "created_at": "2027-01-15T08:00:00.000Z", "updated_at": "2027-01-15T08:05:00.000Z",
             "web_url": "https://gitlab.example.com/acme/platform/infra/-/pipelines/7"}
        p.update(kw)
        return p

    def test_states_map_to_the_common_set(self):  # CI-3
        s = lambda x: gitlab.state_of({"status": x})
        self.assertEqual([s(x) for x in ("created", "pending", "waiting_for_resource", "preparing", "scheduled", "running")],
                         ["queued"] * 5 + ["running"])
        self.assertEqual([s(x) for x in ("success", "skipped", "failed", "canceled", "manual")],
                         ["passed", "passed", "failed", "canceled", "decide"])

    def test_a_pipeline_is_a_build(self):  # CI-1
        x = gitlab.to_build(self.pipe(), "gitlab.example.com", self.P, "main", "you")
        self.assertEqual((x["src"], x["conf"], x["conf_name"], x["project"], x["state"], x["started_by"], x["number"], x["default_branch"]),
                         ("gitlab", self.P, "infra", self.P, "failed", "you", "3", False))
        self.assertTrue(gitlab.to_build(self.pipe(ref="main"), "", self.P, "main")["default_branch"])
        self.assertFalse(gitlab.ours(self.pipe(source="merge_request_event")), "a merge request's pipelines are its checks (CI-9)")
        self.assertFalse(gitlab.ours(self.pipe(ref="refs/merge-requests/4/head")))

    def answers(self, extra=None, access=30):
        a = {"/api/v4/user": {"username": "you"},
             f"/api/v4/projects/{gitlab._q(self.P)}": {"default_branch": "main", "permissions": {"project_access": {"access_level": access}}},
             "status=manual": [self.pipe(id=9, ref="main", status="manual", source="web")],
             "pipelines/9/jobs?scope[]=manual": [{"id": 91, "name": "deploy-production", "status": "manual", "allow_failure": False},
                                                   {"id": 92, "name": "optional", "status": "manual", "allow_failure": True}],
             "username=you": [self.pipe()]}
        a.update(extra or {})
        return a

    def feed(self, answers, repos=(("acme/platform/infra", "OPS-1-fix"),), conn=None):
        from unittest import mock
        from mycenter.services import connections

        def get(conf, path, timeout=30):
            for k, v in answers.items():
                if path == k or (not k.startswith("/") and k in path):
                    return v
            return []
        with mock.patch.object(connections.gitlab, "get", get):
            return gitlab.ADAPTER.builds(conn or {"url": "https://gitlab.example.com", "token": "$T"}, [], list(repos))

    def test_a_pipeline_at_a_manual_job_a_developer_may_play_is_a_decision(self):  # CI-7
        got = self.feed(self.answers())
        d = next(b for b in got["builds"] if b["id"] == "9")
        self.assertEqual((d["state"], d["decision"], d["default_branch"]), ("decide", {"kind": "approve", "what": "deploy-production", "can": True}, True))
        self.assertEqual(rules.verdict(d, ME)["turn"], "mine")
        guest = next(b for b in self.feed(self.answers(access=20))["builds"] if b["id"] == "9")
        self.assertEqual(rules.verdict(guest, ME)["turn"], "machine", "a Reporter cannot play it: another's decision")
        f = next(b for b in got["builds"] if b["id"] == "7")
        self.assertEqual((f["started_by"], rules.verdict(f, ME, ["OPS-1-fix"])["turn"]), ("you", "mine"))  # CI-5, CI-6

    def test_a_protected_branch_lets_a_developer_play_only_where_they_may_push_or_merge(self):  # CI-7
        ref = "repository/branches/main"
        locked = {ref: {"protected": True, "developers_can_push": False, "developers_can_merge": False}}
        pick = lambda got: next(b for b in got["builds"] if b["id"] == "9")["decision"]["can"]
        self.assertFalse(pick(self.feed(self.answers(locked))), "GitLab refuses: not offered")
        self.assertTrue(pick(self.feed(self.answers({ref: {"protected": True, "developers_can_merge": True}}))))
        self.assertTrue(pick(self.feed(self.answers(locked, access=40))), "a Maintainer may")
        self.assertTrue(gitlab.may_play(30, {"protected": False}))

    def test_one_project_i_cannot_read_is_not_all(self):  # SRC-10
        from unittest import mock
        from mycenter.services import connections

        def get(conf, path, timeout=30):
            if "closed" in path:
                raise RuntimeError("GitLab 404: 404 Project Not Found")
            return {"username": "you"} if path.endswith("/user") else [self.pipe()] if "username=" in path else {}
        with mock.patch.object(connections.gitlab, "get", get):
            got = gitlab.ADAPTER.builds({"url": ""}, [], [("acme/closed", "x"), (self.P, "OPS-1-fix")])
            self.assertEqual({b["project"] for b in got["builds"]}, {self.P})
            with self.assertRaises(RuntimeError):
                gitlab.ADAPTER.builds({"url": ""}, [], [("acme/closed", "x")])

    def test_no_project_of_mine_no_request(self):  # bounded: nothing to read, nothing read
        self.assertEqual(self.feed({}, repos=()), {"me": "", "builds": []})

    def test_the_shared_branches_last_two_are_read(self):  # CI-6, CI-12
        asked = []
        from unittest import mock
        from mycenter.services import connections

        def get(conf, path, timeout=30):
            asked.append(path)
            return self.answers({"ref=OPS-1-fix": [self.pipe(ref="release-2")]}).get(path, [])
        with mock.patch.object(connections.gitlab, "get", get):
            gitlab.ADAPTER.builds({"url": "", "shared_branches": ["release-*"]}, [], [(self.P, "OPS-1-fix")])
        self.assertIn(gitlab.path_branch(self.P, "main", 2), asked)

    def test_playing_reads_the_jobs_again_and_plays_what_holds_the_pipeline(self):  # CI-10
        from unittest import mock
        from mycenter.services import connections
        sent = []
        jobs = self.answers()["pipelines/9/jobs?scope[]=manual"]
        with mock.patch.object(connections.gitlab, "get", lambda conf, path, timeout=30: jobs), \
                mock.patch.object(connections.gitlab, "post", lambda conf, path, timeout=30: sent.append(path)):
            gitlab.ADAPTER.approve({"url": ""}, "9", self.P)
        self.assertEqual(sent, [gitlab.path_play(self.P, "91")], "the job that holds it, not the optional one")
        with mock.patch.object(connections.gitlab, "get", lambda conf, path, timeout=30: []):
            with self.assertRaises(RuntimeError):
                gitlab.ADAPTER.approve({"url": ""}, "9", self.P)

    def test_a_log_without_the_runners_marks_up_to_the_failure(self):  # CI-11
        log = ("section_start:1700000000:step_script\r\x1b[0K$ make test\r\nFAIL x\nsection_end:1700000001:step_script\r\x1b[0K"
               "\x1b[31;1mERROR: Job failed: exit code 1\x1b[0;m\nsection_start:1700000002:cleanup\r\x1b[0KCleaning up\n")
        out = gitlab.to_error(ci.ANSI.sub("", gitlab.plain(log)))
        self.assertEqual(out.splitlines(), ["$ make test", "FAIL x", "ERROR: Job failed: exit code 1"])

    def test_a_sessions_project_is_found_by_its_remote(self):  # CI-5
        from unittest import mock
        from mycenter.sessions import links
        srcs = [{"url": "https://gitlab.example.com"}, {"url": "https://git.example.org/gitlab/"}]
        with mock.patch.object(links.cfgmod, "sources", lambda kind, cfg=None: srcs if kind == "gitlab" else []):
            for url, path in (("https://gitlab.example.com/acme/platform/infra.git", "acme/platform/infra"),
                              ("git@gitlab.example.com:acme/infra.git", "acme/infra"),
                              ("ssh://git@gitlab.example.com:2222/acme/sub/x.git", "acme/sub/x"),
                              ("https://git.example.org/gitlab/team/app", "team/app")):
                g = links.gitlab_of(url)
                self.assertEqual((g or {}).get("path"), path, url)
            self.assertEqual(links.gitlab_of("https://gitlab.example.com/acme/platform/infra.git")["owner"], "acme/platform")
            self.assertIsNone(links.gitlab_of("https://github.com/acme/app.git"))
            self.assertIsNone(links.gitlab_of("https://gitlab.com/acme/app.git"), "gitlab.com only when it is set up")

    def test_two_cis_on_one_host_keep_their_rows_apart(self):  # CI-2: a row is approved by its own CI
        from unittest import mock
        from mycenter.sources import builds
        conns = [("gitlab", {"url": "http://127.0.0.1:9/gl"}), ("teamcity", {"url": "http://127.0.0.1:9/tc"})]
        row = {"id": "127.0.0.1:9:Acme_Deploy:main", "src": "teamcity", "state": "decide", "sig": "5", "where": "",
               "decision": {"can": True}, "why": {}}
        done = []
        with mock.patch.object(builds, "connections", lambda: conns), mock.patch.dict(builds._state, items=[row]), \
                mock.patch.object(builds.ADAPTERS["teamcity"], "approve", lambda c, i, p="": done.append(("teamcity", c["url"]))), \
                mock.patch.object(builds.ADAPTERS["gitlab"], "approve", lambda c, i, p="": done.append(("gitlab", c["url"]))), \
                mock.patch.object(builds, "refresh_soon", lambda: None):
            builds.approve(row["id"], "5")
        self.assertEqual(done, [("teamcity", "http://127.0.0.1:9/tc")])


class JenkinsCI(unittest.TestCase):
    """CI-1..CI-3, CI-5, CI-7, CI-10, CI-12 for Jenkins: the jobs a connection names, a multibranch job's branches of
    mine and the shared ones, a build at an input step waits for my answer."""
    J = "payments/ledger-service"

    def b(self, n, **kw):
        x = {"number": n, "url": f"https://ci.example.com/job/payments/job/ledger-service/job/PAY-1/{n}/", "result": "FAILURE",
             "building": False, "timestamp": 1800000000000, "duration": 60000, "displayName": f"#{n}",
             "actions": [{"causes": [{"userId": "you"}]}], "changeSets": [{"items": [{"authorEmail": "you@example.invalid"}]}]}
        x.update(kw)
        return x

    def test_states_map_to_the_common_set(self):  # CI-3: unstable (failed tests) is failed
        s = jenkins.state_of
        self.assertEqual([s({"result": r}) for r in ("SUCCESS", "FAILURE", "UNSTABLE", "ABORTED", "NOT_BUILT")],
                         ["passed", "failed", "failed", "canceled", "canceled"])
        self.assertEqual(s({"building": True}), "running")

    def test_a_build_is_a_build(self):  # CI-1
        x = jenkins.to_build(self.b(7), "ci.example.com", self.J, "PAY-1", False)
        self.assertEqual((x["id"], x["conf"], x["conf_name"], x["state"], x["started_by"], x["authors"], x["number"]),
                         (f"{self.J}#PAY-1#7", self.J, "ledger-service", "failed", "you", ["you@example.invalid"], "7"))
        self.assertEqual(jenkins.Jenkins.build_path(x["id"]),
                         "/job/payments/job/ledger-service/job/PAY-1/7/")
        self.assertEqual(jenkins.branch_seg("feature/x"), "/job/feature%252Fx", "Jenkins names a branch with / as %2F")
        self.assertEqual(rules._num(f"{self.J}#main#12") > rules._num(f"{self.J}#main#9"), True, "the newest by its number")

    def feed(self, branches, waits=(), named=True):
        from unittest import mock
        from mycenter.services import connections
        asked = []

        def get(conf, path, timeout=30):
            asked.append(path)
            if path.startswith("/me/"):
                return {"id": "you"}
            if path.startswith("/api/json"):
                return {"jobs": [{"name": "other"}]}
            if "tree=_class" in path:
                return {"_class": "org.jenkinsci.plugins.workflow.multibranch.WorkflowMultiBranchProject",
                        "jobs": [{"name": n} for n in ("PAY-1", "main", "feature%2Fx", "someone-else")]}
            if "pendingInputActions" in path:
                return list(waits)
            if "/job/main/" in path:
                return {"builds": [self.b(5, building=True, result=None, url="https://ci.example.com/job/payments/job/ledger-service/job/main/5/",
                                          actions=[{"causes": [{"userId": "maya"}]}])]}
            return {"builds": [self.b(7)]}
        with mock.patch.object(connections.jenkins, "get", get):
            got = jenkins.ADAPTER.builds({"url": "https://ci.example.com", "jobs": [self.J] if named else []}, branches)
        return got, asked

    def test_only_the_branches_of_my_sessions_and_the_shared_ones_are_read(self):  # CI-5, CI-12
        got, asked = self.feed(["PAY-1", "feature/x"])
        read = [p for p in asked if "tree=builds" in p]
        self.assertEqual(len(read), 3)  # PAY-1, feature/x and main; not someone-else's
        self.assertFalse(any("someone-else" in p for p in read))
        self.assertEqual({b["branch"] for b in got["builds"]}, {"PAY-1", "feature/x", "main"})
        _, asked = self.feed([], named=False)
        self.assertIn("/job/other/api/json?tree=_class,name,jobs[name,_class]{0,200}", asked, "without jobs: the top-level ones")

    def test_a_build_at_an_input_waits_for_its_answer_only_when_it_is_mine(self):  # CI-7
        w = [{"id": "Deploy", "message": "Deploy to production?"}]
        got, _ = self.feed(["PAY-1"], w)
        d = next(b for b in got["builds"] if b["branch"] == "main")
        self.assertEqual((d["state"], d["decision"]["kind"], d["decision"]["what"], d["decision"]["can"]),
                         ("decide", "input", "Deploy to production?", False), "Maya's build on main: not mine to answer")
        self.assertEqual(rules.verdict(d, ME)["reasons"], [{"code": "ci_waits_other"}])

    def test_answering_reads_the_build_again_and_proceeds(self):  # CI-10
        from unittest import mock
        from mycenter.services import connections
        sent = []
        with mock.patch.object(connections.jenkins, "get", lambda conf, path, timeout=30: [{"id": "Deploy"}]), \
                mock.patch.object(connections.jenkins, "post", lambda conf, path, timeout=30: sent.append(path)):
            jenkins.ADAPTER.approve({"url": ""}, f"{self.J}#main#5", self.J)
        self.assertEqual(sent, ["/job/payments/job/ledger-service/job/main/5/input/Deploy/proceedEmpty"])
        with mock.patch.object(connections.jenkins, "get", lambda conf, path, timeout=30: []):
            with self.assertRaises(RuntimeError):
                jenkins.ADAPTER.approve({"url": ""}, f"{self.J}#main#5", self.J)

    def test_the_log_up_to_the_failure(self):  # CI-11
        log = "[Pipeline] sh\n+ make test\nFAIL x\nERROR: script returned exit code 1\n[Pipeline] }\nFinished: FAILURE\n"
        self.assertEqual(jenkins.to_error(log).splitlines(), ["+ make test", "FAIL x", "ERROR: script returned exit code 1", "Finished: FAILURE"])


class PullRequestChecks(unittest.TestCase):
    """CI-9: a pull request's checks are builds on its head commit; a build that is one is shown in the PR's row."""

    def test_github_checks_are_builds(self):
        from unittest import mock
        from mycenter.sources import prs
        ctx = [{"__typename": "CheckRun", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE", "isRequired": True,
                "detailsUrl": "https://github.com/acme/app/actions/runs/1"},
               {"__typename": "CheckRun", "name": "lint", "status": "IN_PROGRESS", "conclusion": None, "isRequired": False},
               {"__typename": "StatusContext", "context": "sonar", "state": "FAILURE", "isRequired": False, "targetUrl": "https://sonar.example.com/x"}]
        node = {"node": {"commits": {"nodes": [{"commit": {"statusCheckRollup": {"contexts": {"nodes": ctx}}}}]}}}
        with mock.patch.object(prs.connections.github, "graphql", lambda q, timeout=60, **v: node):
            failed, running, got = prs._gh_required("PR_1")
        self.assertEqual((failed, running), (["test"], []))  # PR-6's required checks, as before
        self.assertEqual([(b["conf_name"], b["state"], b["url"], b["required"]) for b in got],
                         [("test", "failed", "https://github.com/acme/app/actions/runs/1", True), ("lint", "running", "", False),
                          ("sonar", "failed", "https://sonar.example.com/x", False)])

    def test_bitbucket_checks_are_builds(self):
        from unittest import mock
        from mycenter.sources import prs
        vals = {"values": [{"key": "c", "name": "Acme / Compile", "state": "FAILED", "url": "https://tc.example.com/build/1"},
                           {"key": "t", "state": "INPROGRESS", "url": ""}]}
        with mock.patch.object(prs.connections.bitbucket, "get", lambda path, **kw: vals):
            got = prs._bb_builds("abc")
        self.assertEqual([(b["conf_name"], b["state"]) for b in got], [("Acme / Compile", "failed"), ("t", "running")])

    def test_a_build_that_is_a_check_goes_to_the_pr_row(self):
        from mycenter.board import views
        mine = [{"key": "gh:acme/app#7", "src": "GH", "branch": "PAY-1-fix", "project": "acme", "repo": "app"}]
        red = {"state": "failed", "branch": "PAY-1-fix", "src": "github", "where": "acme/app"}
        self.assertEqual(views.pr_of(red, mine), "gh:acme/app#7")
        self.assertIsNone(views.pr_of({**red, "where": "acme/other"}, mine), "another repository's run")
        self.assertIsNone(views.pr_of({**red, "branch": "main"}, mine))
        self.assertEqual(views.pr_of({"state": "failed", "branch": "PAY-1-fix", "src": "teamcity", "where": "Acme / Payments"}, mine),
                         "gh:acme/app#7")  # TeamCity has no repository: by the branch
        self.assertIsNone(views.pr_of({**red, "state": "decide"}, mine), "a decision keeps its row: the PR's has no Approve")
        # #826: a code host's own CI matches only its own host, server and repository; in doubt a build keeps its row
        gl = {"key": "gl:team/app#3", "src": "GL", "branch": "feature", "project": "team", "repo": "app", "path": "team/app",
              "base": "https://gitlab-a.example.org"}
        gt = {"key": "gt:team/app#4", "src": "GT", "branch": "feature", "project": "team", "repo": "app", "path": "team/app",
              "base": "https://gitea.example.org"}
        gh = {**mine[0], "branch": "feature"}
        run = {"state": "failed", "branch": "feature", "where": "team/app"}
        self.assertEqual(views.pr_of({**run, "src": "gitlab", "conn": "gitlab-a.example.org"}, [gh, gl, gt]), "gl:team/app#3")
        self.assertIsNone(views.pr_of({**run, "src": "gitlab", "conn": "gitlab-b.example.org"}, [gh, gl, gt]), "another GitLab")
        self.assertEqual(views.pr_of({**run, "src": "gitea", "conn": "gitea.example.org"}, [gh, gl, gt]), "gt:team/app#4")
        self.assertIsNone(views.pr_of({**run, "src": "gitea", "conn": "gitea.example.org", "where": "other/app"}, [gt]), "another repository")
        self.assertIsNone(views.pr_of({**run, "src": "github", "where": "team/app"}, [gl]), "GitHub's run is no GitLab MR's")
        self.assertIsNone(views.pr_of({**run, "src": "gitlab", "conn": "gitlab-a.example.org", "where": ""}, [gl]), "no repository")
        self.assertIsNone(views.pr_of({**run, "src": "teamcity"}, [gh, gl]), "by the branch only, two PRs it could be")
        self.assertEqual(views.pr_of({**run, "src": "teamcity"}, [gl]), "gl:team/app#3")


class NotTheModels(unittest.TestCase):
    def test_a_failed_build_of_mine_waits_for_me_whatever_the_model_says(self):
        """RAD-4 (#826): the model says only whether a conversation's last word asks something: whether a build waits
        for me is the CI rules' (and the user's); the model is not even asked."""
        import time
        from unittest import mock
        from mycenter.board import checks, views
        from mycenter.sessions import fit
        from mycenter.sources import builds, prs
        job = ci.build(src="github", id="1", conn="github", project="o/r", branch="x", conf="ci", conf_name="ci", started_by="me", state="failed")
        items = builds.items_of([job], {"me"}, [], [], time.time())
        with mock.patch.object(fit, "known", return_value=([], {})), mock.patch.object(prs, "snapshot", return_value={"mine": []}), \
                mock.patch.object(checks, "verdict", return_value={"wants": False}) as asked:
            got = views.feed_out("builds", {"items": items})["items"][0]
        self.assertEqual((got["needs_me"], got["checked"]), (True, None))
        asked.assert_not_called()


class FixIt(unittest.TestCase):
    """CI-11: Fix it on a failed build: a session in its repository on its branch, whose first message holds the link,
    what failed and the end of the log, cut to a size; the session gets no way to start a build (CI-10)."""

    def test_the_details_are_cut_to_a_size(self):
        d = ci.cut({"log": "\n".join(f"line {i}" for i in range(500)), "tests": [{"name": "t" * 5000, "details": "x"}] * 50,
                    "problems": ["p"] * 50, "jobs": [{"name": "j", "url": "u"}]})
        self.assertEqual(len(d["log"].splitlines()), ci.LOG_LINES)
        self.assertTrue(d["log"].endswith("line 499"))
        self.assertEqual((len(d["tests"]), len(d["tests"][0]["name"]), len(d["problems"])), (ci.ITEMS, ci.ITEM_CHARS, ci.ITEMS))
        self.assertEqual(ci.cut({"log": "\x1b[36;1mred\x1b[0m"})["log"], "red")
        self.assertEqual(github.to_error("a\n##[error]boom\ncleanup"), "a\n##[error]boom")  # GitHub's clean-up after the error

    def test_the_first_message_holds_the_link_what_failed_and_the_log(self):
        from mycenter.settings import i18n
        item = {"conf": "Build", "branch": "PAY-1-fix", "src": "teamcity", "url": "https://tc.example.com/build/5"}
        text = i18n.build_fix("en", item, {"problems": ["Tests failed: 1"], "tests": [{"name": "T.a", "details": "boom"}],
                                           "jobs": [], "log": "the end"})
        for part in ("https://tc.example.com/build/5", "PAY-1-fix", "Tests failed: 1", "T.a: boom", "the end", "Do not start builds"):
            self.assertIn(part, text)
        self.assertIn("https://tc.example.com/build/5", i18n.build_fix("ru", item, {}))  # the CI told nothing more: the link

    def test_teamcity_details(self):
        from unittest import mock
        from mycenter.services import connections
        ans = {"problemOccurrences": {"problemOccurrence": [{"type": "TC_EXIT_CODE", "details": "exit code 1"}]},
               "testOccurrences": {"testOccurrence": [{"name": "T.a", "details": "boom"}]}}
        with mock.patch.object(connections.teamcity, "api", lambda c, path, timeout=20: json.dumps(next(v for k, v in ans.items() if k in path))), \
                mock.patch.object(connections.teamcity, "log", lambda c, i, n, timeout=30: "a\nb\nStep run (Command Line) failed\nPublishing artifacts\n"):
            d = teamcity.ADAPTER.details({}, "5")
        self.assertEqual((d["problems"], d["tests"], d["log"]), (["exit code 1"], [{"name": "T.a", "details": "boom"}],
                                                                 "a\nb\nStep run (Command Line) failed"))  # without what comes after

    def test_the_new_session_goes_to_the_builds_repository_and_branch(self):
        from unittest import mock
        from mycenter.board import asks
        from mycenter.sources import builds
        made = {}
        item = {"id": "github:acme/app/build.yml:PAY-1-fix", "src": "github", "where": "acme/app", "branch": "PAY-1-fix",
                "key": "PAY-1", "title": "Build", "conf": "Build", "url": "u", "sessions": []}
        with mock.patch.object(builds, "details", lambda i: {}), mock.patch.object(asks.repos, "clone_of", lambda r, host="gh": "/src/app" if r == "acme/app" and host == "gh" else None), \
                mock.patch.object(asks.repos, "work_dir", lambda **kw: made.update(kw) or "/places/PAY-1/app"), \
                mock.patch.object(asks.links, "repo_of", lambda d: {"host": "gh"}), mock.patch.object(asks.actions, "in_app", lambda: False), \
                mock.patch.object(asks.actions, "launch", lambda cwd, name=None, prompt=None, **kw: made.update(cwd=cwd, prompt=prompt) or "new-sid"):
            r = asks.build_fix(item, "en")
        self.assertEqual((r, made["clone"], made["branch"], made["cwd"]), ({"result": "created", "sid": "new-sid"}, "/src/app", "PAY-1-fix", "/places/PAY-1/app"))
        self.assertIn("PAY-1-fix", made["prompt"])
        with mock.patch.object(builds, "details", lambda i: {}), mock.patch.object(asks.repos, "clone_of", lambda r, host="gh": None):
            self.assertEqual(asks.build_fix({**item, "branch": "main", "why": {"shared": True}}, "en")["result"], "choose_dir")


def builds_items(bs):
    from mycenter.sources import builds
    return builds.items_of(bs, ME, [], [], 1_800_000_000)


class Settings(unittest.TestCase):
    """CI-13: a CI is a source kind: its fields are in the reference and the form, checked, and found for Claude."""

    def test_the_fields_are_in_the_reference(self):
        from mycenter.settings import reference
        for f in ("me", "me_emails", "shared_branches"):
            self.assertIn(f"teamcity[].{f}", reference.entries())

    def test_github_actions_can_be_switched_off(self):  # CI-13
        from unittest import mock
        from mycenter.settings import confgate, reference
        from mycenter.sources import builds
        for f in ("actions", "me", "me_emails"):
            self.assertIn(f"github.{f}", reference.entries())
        self.assertEqual(confgate.validate({"github": {"cli": "gh", "actions": "no"}}), [{"path": "github.actions", "problem": "true or false"}])
        with mock.patch.object(builds.cfgmod, "sources", lambda k: [{"cli": "gh", "actions": False}] if k == "github" else []):
            self.assertEqual(builds.connections(), [])
        with mock.patch.object(builds.cfgmod, "sources", lambda k: [{"cli": "gh"}] if k == "github" else []):
            self.assertEqual(builds.connections(), [("github", {"cli": "gh"})])
            with mock.patch.object(builds, "REPOS", lambda: []):
                self.assertFalse(builds.enabled(), "a fresh board: GitHub's default is no source of its own (RAD-15)")
            with mock.patch.object(builds, "REPOS", lambda: [("acme/app", "main")]):
                self.assertTrue(builds.enabled())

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
                mock.patch.object(teamcity.ADAPTER, "builds", lambda c, br, rp=None: {"me": c["me"], "builds": [rel]}), \
                mock.patch.object(builds.time, "time", lambda: 1_800_000_000):
            builds.poll()
        it = builds.snapshot()["items"][0]
        self.assertEqual((it["why"]["mine"], it["why"]["shared"], it["group"]), ("commit", True, "done"))


if __name__ == "__main__":
    unittest.main()
