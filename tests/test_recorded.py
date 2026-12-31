"""DEMO-12: the demo answers as the real systems do. Real answers are recorded in tests/recorded/<system>/ by
bin/record.py; here the board's parser runs on them, and the demo's stand-in's answer to the same request is checked
against them: no field the real one lacks, the same types, only states the real one has."""
import glob, json, os, re, unittest, urllib.error, urllib.parse

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import demo, demo_cli
from mycenter.board.demo import answer_shape as shape
from mycenter.sessions import links

REC = os.path.join(ROOT, "tests", "recorded")
ENUMS = {"state", "status"}  # the fields whose values the board decides on


def load(system):
    out = []
    for p in sorted(glob.glob(os.path.join(REC, system, "*.json"))):
        with open(p, encoding="utf-8") as f:
            out.append((os.path.basename(p), json.load(f)))
    return out


def values(x, key, out=None):
    out = set() if out is None else out
    if isinstance(x, dict):
        for k, v in x.items():
            if k == key and isinstance(v, str):
                out.add(v)
            values(v, key, out)
    elif isinstance(x, list):
        for v in x:
            values(v, key, out)
    return out


def scenario():
    with open(demo.SCENARIO, encoding="utf-8") as f:
        return json.load(f)


def mock_tc(sc):
    import time
    return demo_cli.TC(sc, time.time(), "http://127.0.0.1:1")  # the world's moment: now (Windows has no time before 1970)


class TeamCity(unittest.TestCase):
    """DEMO-12 for TeamCity: the build chains of a branch (sessions/links.py)."""

    def setUp(self):
        self.recs = load("teamcity")
        self.assertTrue(self.recs, "no TeamCity recordings: run bin/record.py teamcity")
        self.sc = scenario()

    def test_every_request_the_board_makes_has_a_recording(self):
        # the board asks one kind of request, by branch: each branch of the scenario's builds has its recording
        asked = set(builds_requests(self.sc))
        recorded = {r["request"] for _, r in self.recs}
        self.assertEqual(sorted(asked - recorded), [], "record these with bin/record.py teamcity")

    def test_the_parser_reads_the_recordings_as_the_scenario_means(self):
        for name, r in self.recs:
            if r.get("use") != "chains":
                continue
            with self.subTest(name):
                chain = self.sc["teamcity"]["builds"][r["branch"]]
                groups = links.tc_chains(r["answer"], "tc")
                deps_of = {d for b in chain for d in b.get("deps", [])}
                self.assertEqual(len(groups), sum(1 for i in range(len(chain)) if i not in deps_of), "one chain per top")
                self.assertEqual(sum(g["count"] for g in groups), len(chain))
                running = any(b.get("state") in ("running", "queued") for b in chain)  # a chain not finished yet
                self.assertEqual(any(g["state"] == "running" for g in groups), running)
                failed = sum(1 for b in chain if b.get("status") == "FAILURE" and b.get("state", "finished") == "finished")
                self.assertEqual(sum(g["failed"] for g in groups), failed)
                deps = {m["name"]: len(m["deps"]) for g in groups for m in g["members"]}
                self.assertEqual(deps, {b["name"]: len(b.get("deps", [])) for b in chain})

    def test_the_demo_answers_in_the_recorded_shape(self):
        tc = mock_tc(self.sc)
        for name, r in sorted(self.recs, key=lambda x: x[1].get("use") == "approve"):  # the approval last, as recorded
            with self.subTest(name):
                if r.get("use") == "approve":  # CI-10: the demo's build that waits for "you"
                    bid = next(b["id"] for b in tc.all() if (b.get("approvalInfo") or {}).get("canBeApprovedByCurrentUser"))
                    out, code = tc.run(["api", r["request"].replace("{id}", str(bid)), "-X", "POST"])
                elif r.get("use") == "fix":  # CI-11: a failed build's problems, tests and log
                    bid = str(next(b["id"] for b in tc.all() if b["status"] == "FAILURE" and b["state"] == "finished"))
                    req = r["request"].replace("{failed}", bid)
                    out, code = tc.run(req.split() if req.startswith("run log") else ["api", req])
                    if isinstance(r["answer"], str):  # the log: text lines as the CLI prints them
                        self.assertEqual(code, 0)
                        self.assertTrue(out.strip() and r["answer"].strip())
                        continue
                else:
                    out, code = tc.run(["api", r["request"]])
                self.assertEqual(code, 0)
                mine, real = shape(json.loads(out)), shape(r["answer"])
                extra = sorted(p for p in mine if p not in real)
                self.assertEqual(extra, [], "the demo gives fields the real TeamCity does not")
                for p, types in mine.items():
                    self.assertLessEqual(types - {"null"}, real[p] | {"null"} if "null" in real[p] else real[p], p)
                for k in ENUMS:
                    real_values = set().union(*(values(x["answer"], k) for _, x in self.recs))
                    self.assertLessEqual(values(json.loads(out), k), real_values, k)


def live_branches(sc):
    return demo.tc_live_branches(sc)


def builds_requests(sc):
    return [p for _, p in demo.tc_requests(sc)]


def expected(sc):
    """What the scenario means for my builds (CI-5..CI-8): {(configuration, branch): group}."""
    t, live = sc["teamcity"], set(live_branches(sc))
    out = {}
    for br, chain in t["builds"].items():
        shared = br == t.get("default")
        for b in chain:
            if b.get("state") == "queued" and b.get("approve"):  # CI-7: my decision waits for me, another's is not mine
                if "you" in b["approve"]:
                    out[(b["name"], br)] = "me"
                continue
            mine = b.get("by") == "you" or (br in live and not shared) or b.get("author") == "you"
            if not mine:
                continue
            if b.get("state") in ("running", "queued"):
                g = "machine"
            elif b.get("status") == "FAILURE" and (not shared or b.get("prev") in (None, "SUCCESS")):
                g = "me"
            else:
                g = "done"
            out[(b["name"], br)] = g
    return out


def feed_items(sc, answer):
    """The builds feed's items when TeamCity answers by answer(path) (a recording or the demo's stand-in)."""
    from unittest import mock
    from mycenter.rules import builds as rules
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sources import builds
    from mycenter.sources.ci import teamcity
    conn = {"url": "http://localhost:8111"}
    with mock.patch.object(connections.teamcity, "api", lambda c, path, timeout=20: answer(path)):
        got = teamcity.ADAPTER.builds(conn, live_branches(sc))
    now = max(builds._epoch(b["finished"] or b["started"]) for b in got["builds"]) + 60  # as when it was recorded
    items = builds.items_of(got["builds"], rules.me_names(got["me"]), live_branches(sc), [], now)
    return {(i["conf"], i["branch"]): i["group"] for i in items}


class Builds(unittest.TestCase):
    """DEMO-12, CI-5, CI-6, CI-8: the builds feed on the recorded TeamCity and on the demo's stand-in gives what the scenario
    means."""

    def setUp(self):
        self.sc = scenario()
        self.recs = {r["request"]: r["answer"] for _, r in load("teamcity")}

    def test_on_the_recordings(self):
        def answer(path):
            self.assertIn(path, self.recs, "record it with bin/record.py teamcity")
            return json.dumps(self.recs[path])
        self.assertEqual(feed_items(self.sc, answer), expected(self.sc))

    def test_on_the_demo(self):
        tc = mock_tc(self.sc)
        self.assertEqual(feed_items(self.sc, lambda path: tc.run(["api", path])[0]), expected(self.sc))

    def test_approving_on_the_demo_takes_the_row_away(self):  # CI-8, CI-10
        tc = mock_tc(self.sc)
        bid = next(b["id"] for b in tc.all() if (b.get("approvalInfo") or {}).get("canBeApprovedByCurrentUser"))
        from mycenter.sources.ci import teamcity
        self.assertEqual(tc.run(["api", teamcity.path_approve(str(bid))])[1], 1, "a GET approves nothing")
        self.assertEqual(tc.run(["api", teamcity.path_approve(str(bid)), "-X", "POST"])[1], 0)
        self.assertEqual(tc.run(["api", teamcity.path_approve(str(bid)), "-X", "POST"])[1], 1, "once")
        got, want = feed_items(self.sc, lambda path: tc.run(["api", path])[0]), expected(self.sc)
        key = ("[3.0] Deploy to staging", "release-3.2")
        self.assertEqual((want[key], got[key]), ("me", "machine"))  # approved: it waits for an agent now, not for me
        self.assertEqual({k: v for k, v in got.items() if k != key}, {k: v for k, v in want.items() if k != key})


def gh_expected(sc):
    """What the scenario means for my GitHub runs (CI-5..CI-8): {(workflow, branch): group}."""
    a, live = sc["actions"], {b for _, b in demo.gh_live_repos(sc)}
    out = {}
    for br, chain in a["runs"].items():
        shared = br == a["default"]
        for r in chain:
            if r.get("status") == "waiting":
                if "you" in r.get("approve", []):
                    out[(r["name"], br)] = "me"
                continue
            if not (r.get("by") == "you" or r.get("author") == "you" or (br in live and not shared)):
                continue
            red = r.get("conclusion") == "failure" and (not shared or r.get("prev") in (None, "success"))
            out[(r["name"], br)] = "me" if red else "done"
    return out


def gh_items(sc, answer):
    """The builds feed's items for GitHub when gh answers by answer(path) (a recording or the demo's stand-in)."""
    from unittest import mock
    from mycenter.rules import builds as rules
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sources import builds
    from mycenter.sources.ci import github
    with mock.patch.object(connections.github, "rest", lambda path, jq=None, timeout=60, conf=None: answer(path)), \
            mock.patch.object(connections.github, "cli", lambda conf=None: "gh"):
        got = github.ADAPTER.builds({"cli": "gh"}, [], demo.gh_live_repos(sc))
    now = max(builds._epoch(b["finished"] or b["started"]) for b in got["builds"]) + 60
    items = builds.items_of(got["builds"], rules.me_names(got["me"]), [b for _, b in demo.gh_live_repos(sc)], [], now)
    return {(i["conf"], i["branch"]): i["group"] for i in items}


def jq_of(path):
    from mycenter.sources.ci import github
    return github.jq_of(path)


def mock_gh(sc):
    import time
    return demo_cli.GH(sc, time.time())


class GitHubActions(unittest.TestCase):
    """DEMO-12, CI-5..CI-8, CI-10 for GitHub Actions: recorded in the sandbox repository (bin/record.py github, by hand: its
    runs are all the owner's, recorded as "you"; a run started by someone else is the demo's only)."""

    def setUp(self):
        self.sc = scenario()
        self.recs = load("github")
        self.assertTrue(self.recs, "no GitHub recordings: run bin/record.py github")
        self.by = {r["request"]: r["answer"] for _, r in self.recs if r["use"] != "approve"}

    def answer(self, path):
        key = re.sub(r"/runs/\d+/", "/runs/{id}/", path)
        self.assertIn(key, self.by, "record it with bin/record.py github")
        return json.dumps(self.by[key])

    def test_fix_it_reads_what_failed_in_the_recordings(self):  # CI-11
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources.ci import github
        fix = {r["request"]: r["answer"] for _, r in self.recs if r["use"] == "fix"}

        def rest(path, jq=None, timeout=60, conf=None):
            key = re.sub(r"/runs/\d+/", "/runs/{run}/", re.sub(r"/(check-runs|jobs)/\d+/", r"/\1/{job}/", path))
            self.assertIn(key, fix)
            a = fix[key]
            if isinstance(a, dict) and "jobs" in a:  # the recorded job is the one asked for next
                a = {"jobs": [{**j, "id": 1} for j in a["jobs"]]}
            return a if isinstance(a, str) else json.dumps(a)
        with mock.patch.object(connections.github, "rest", rest):
            d = github.ADAPTER.details({"cli": "gh"}, "5", self.sc["actions"]["repo"])
        self.assertTrue(d["jobs"] and d["problems"] and d["log"], d)
        self.assertNotRegex(d["log"], r"^\d{4}-\d\d-\d\dT", "the log without GitHub's time stamps")

    def test_every_request_the_board_makes_has_a_recording(self):
        asked = {r for _, r in demo.gh_requests(self.sc)}
        self.assertEqual(sorted(asked - {r["request"] for _, r in self.recs}), [], "record these with bin/record.py github")

    def test_on_the_recordings(self):
        self.assertEqual(gh_items(self.sc, self.answer), gh_expected(self.sc))

    def test_on_the_demo(self):
        gh = mock_gh(self.sc)
        self.assertEqual(gh_items(self.sc, lambda path: gh.run(["api", path, "--jq", jq_of(path)])[0]), gh_expected(self.sc))

    def test_the_demo_answers_in_the_recorded_shape(self):
        gh = mock_gh(self.sc)
        wid = next(r["id"] for r in gh.actions.all() if r["status"] == "waiting")
        run = next(r["id"] for r in gh.actions.all() if r["conclusion"] == "failure")
        for name, r in sorted(self.recs, key=lambda x: x[1]["use"] == "approve"):
            with self.subTest(name):
                path = r["request"].replace("{id}", str(wid)).replace("{run}", str(run)).replace("{job}", str(run * 10 + 1))
                if r["use"] == "approve":
                    out, code = gh.run(["api", "-X", "POST", path, "-f", "state=approved", "-F", "environment_ids[]=9001"])
                else:
                    out, code = gh.run(["api", path, "--jq", jq_of(path)])
                self.assertEqual(code, 0)
                if isinstance(r["answer"], str):  # a job's log: text, its lines after GitHub's time stamps
                    stamp = r"\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z "
                    self.assertTrue(re.match(stamp, out) and re.match(stamp, r["answer"]))
                    continue
                mine, real = shape(json.loads(out)), shape(r["answer"])
                self.assertEqual(sorted(p for p in mine if p not in real), [], "the demo gives fields the real GitHub does not")
                for p, types in mine.items():
                    self.assertLessEqual(types - {"null"}, real[p] | {"null"} if "null" in real[p] else real[p], p)
                for k in ("status", "conclusion"):
                    real_values = set().union(*(values(x["answer"], k) for _, x in self.recs))
                    self.assertLessEqual(values(json.loads(out), k), real_values, k)

    def test_approving_on_the_demo_takes_the_row_away(self):  # CI-8, CI-10
        gh = mock_gh(self.sc)
        wid = next(r["id"] for r in gh.actions.all() if r["status"] == "waiting")
        path = f"repos/{self.sc['actions']['repo']}/actions/runs/{wid}/pending_deployments"
        self.assertEqual(gh.run(["api", "-X", "POST", path, "-F", "environment_ids[]=9001"])[1], 0)
        self.assertEqual(gh.run(["api", "-X", "POST", path, "-F", "environment_ids[]=9001"])[1], 1, "once")
        got = gh_items(self.sc, lambda p: gh.run(["api", p, "--jq", jq_of(p)])[0])
        self.assertNotIn("me", [g for (wf, _), g in got.items() if wf == "Deploy to staging"])


def gl_expected(sc):
    """What the scenario means for my GitLab pipelines (CI-5..CI-8): {branch: group} (a project is one configuration)."""
    g, live = sc["gitlab"], {b for _, b in demo.gl_live_projects(sc)}
    out = {}
    for br, chain in g["pipelines"].items():
        p, shared = chain[0], br == g["default"]
        if p.get("status") == "manual":
            out[br] = "me" if g.get("access", 30) >= 30 else "machine"
            continue
        if not (p.get("by") == "you" or (br in live and not shared)):
            continue
        red = p.get("status") == "failed" and (not shared or p.get("prev") in (None, "success"))
        out[br] = "me" if red else "done"
    return out


def gl_items(sc, answer):
    """The builds feed's items for GitLab when the server answers by answer(path) (a recording or the demo's stand-in)."""
    from unittest import mock
    from mycenter.rules import builds as rules
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sources import builds
    from mycenter.sources.ci import gitlab
    with mock.patch.object(connections.gitlab, "get", lambda conf, path, timeout=30: answer(path)):
        got = gitlab.ADAPTER.builds({"url": "http://localhost", "token": "$T"}, [], demo.gl_live_projects(sc))
    now = max(builds._epoch(b["finished"] or b["started"]) for b in got["builds"]) + 60
    items = builds.items_of(got["builds"], rules.me_names(got["me"]), [b for _, b in demo.gl_live_projects(sc)], [], now)
    return {i["branch"]: i["group"] for i in items}


def mock_gl(sc):
    import time
    from mycenter.board import demo_mock
    return demo_mock.World(sc, time.time(), "http://127.0.0.1:1")


def gl_demo_answer(world, path):
    u = urllib.parse.urlsplit(path)
    return world.gl_get(u.path, dict(urllib.parse.parse_qsl(u.query)))


class GitLabCI(unittest.TestCase):
    """DEMO-12, CI-5..CI-8, CI-10, CI-11 for GitLab CI: recorded from GitLab CE in a container (bin/record.py gitlab), as
    the user "you", a Developer of the scenario's project."""

    def setUp(self):
        self.sc = scenario()
        self.recs = load("gitlab")
        self.assertTrue(self.recs, "no GitLab recordings: run bin/record.py gitlab")
        self.by = {r["request"]: r["answer"] for _, r in self.recs if r["use"] != "approve"}

    def answer(self, path):
        key = re.sub(r"/pipelines/\d+/", "/pipelines/{pipeline}/", re.sub(r"/jobs/\d+/", "/jobs/{job}/", path))
        self.assertIn(key, self.by, "record it with bin/record.py gitlab")
        return self.by[key]

    def test_every_request_the_board_makes_has_a_recording(self):
        asked = {r for _, r in demo.gl_requests(self.sc)}
        self.assertEqual(sorted(asked - {r["request"] for _, r in self.recs}), [], "record these with bin/record.py gitlab")

    def test_on_the_recordings(self):
        self.assertEqual(gl_items(self.sc, self.answer), gl_expected(self.sc))

    def test_on_the_demo(self):
        w = mock_gl(self.sc)
        self.assertEqual(gl_items(self.sc, lambda p: gl_demo_answer(w, p)), gl_expected(self.sc))

    def test_fix_it_reads_what_failed_in_the_recordings(self):  # CI-11
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources.ci import gitlab
        with mock.patch.object(connections.gitlab, "get", lambda conf, path, timeout=30: self.answer(path)), \
                mock.patch.object(connections.gitlab, "text", lambda conf, path, timeout=30: self.answer(path)):
            d = gitlab.ADAPTER.details({"url": ""}, "5", self.sc["gitlab"]["project"])
        self.assertTrue(d["jobs"] and d["problems"] and d["tests"] and d["log"], d)
        self.assertNotIn("section_", d["log"], "the log without the runner's marks")
        self.assertRegex(d["log"].splitlines()[-1], r"^ERROR: Job failed", "cut where the job failed")

    def test_the_demo_answers_in_the_recorded_shape(self):
        w = mock_gl(self.sc)
        ps = w.gl_all()
        manual = next(p["id"] for p in ps if p["status"] == "manual")
        failed = next(p["id"] for p in ps if p["status"] == "failed")
        mrs = {q for _, q in demo.gl_mr_requests(self.sc)}  # the merge requests' answers: their own test below
        for name, r in sorted(self.recs, key=lambda x: x[1]["use"] == "approve"):
            if r["request"] in mrs or r["use"] == "lists":  # their own tests
                continue
            with self.subTest(name):
                req = r["request"]
                path = req.replace("{pipeline}", str(failed if r["use"] == "fix" else manual)) \
                    .replace("{job}", str(manual * 10 + 2 if r["use"] == "approve" else failed * 10 + 1))
                if r["use"] == "approve":
                    got = w.gl_post(path)
                elif req.endswith("/trace"):
                    got = w.gl_trace(path)
                    self.assertIn("ERROR: Job failed", got)
                    self.assertIn("section_start:", r["answer"])
                    self.assertIn("section_start:", got)
                    continue
                else:
                    got = gl_demo_answer(w, path)
                self.assertIsNotNone(got, path)
                mine, real = shape(got), shape(r["answer"])
                self.assertEqual(sorted(p for p in mine if p not in real), [], "the demo gives fields the real GitLab does not")
                for p, types in mine.items():
                    self.assertLessEqual(types - {"null"}, real[p] | {"null"} if "null" in real[p] else real[p], p)
                real_values = set().union(*(values(x["answer"], "status") for _, x in self.recs))
                self.assertLessEqual(values(got, "status") - {"manual"} if r["use"] == "approve" else values(got, "status"),
                                     real_values, "status")

    def mr_key(self, path):
        return re.sub(r"/projects/\d+/merge_requests/\d+", "/projects/{pid}/merge_requests/{iid}", path)

    def test_every_merge_request_request_has_a_recording(self):  # #184
        asked = {r for _, r in demo.gl_mr_requests(self.sc)}
        self.assertEqual(sorted(asked - {r["request"] for _, r in self.recs}), [], "record these with bin/record.py gitlab")

    def test_merge_requests_on_the_recordings(self):  # PR-1, PR-6, CI-9: mine waits for me: Maya's question, the red pipeline
        from unittest import mock
        from mycenter.rules import turn
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources import prs
        by = dict(self.by)
        get = lambda conf, path, timeout=30: by.get(self.mr_key(path)) if self.mr_key(path) in by else self.answer(path)
        prs._gl_cache.clear()
        with mock.patch.object(connections.gitlab, "get", get), mock.patch.object(prs, "rules", lambda: {}), \
                mock.patch.object(prs.cfgmod, "sources", lambda kind, cfg=None: [{"url": "http://localhost", "me": "you"}] if kind == "gitlab" else []):
            tr = turn.Rules.of({})
            tr.ask = None
            mine, reviews, errors = prs._poll_gl({}, tr)
        self.assertEqual(errors, [])
        m = next(p for p in mine if p["branch"] == "OPS-81-timeout-alert")
        self.assertEqual((m["category"], m["checks"]), ("me", "failed"))
        self.assertIn("replied_ok", [r["code"] for r in m["reasons"]])  # PR-11: Maya wrote in it and approved at the head
        self.assertTrue(m["builds"] and all(b["url"] for b in m["builds"]), m["builds"])
        self.assertEqual([r["state"] for r in m["reviewers"] if r["login"] == "maya"], ["approved"])  # her verdict, a system note
        self.assertEqual([p["category"] for p in reviews], ["me"], "Maya's merge request waits for my review")

    def test_the_demo_merge_requests_answer_in_the_recorded_shape(self):
        w = mock_gl(self.sc)
        for use, req in demo.gl_mr_requests(self.sc):
            with self.subTest(req):
                real = next(r["answer"] for _, r in self.recs if r["request"] == req)
                got = gl_demo_answer(w, req.replace("{pid}", "77").replace("{iid}", "3"))
                self.assertIsNotNone(got, req)
                mine, rec = shape(got), shape(real)
                self.assertEqual(sorted(p for p in mine if p not in rec), [], "the demo gives fields the real GitLab does not")
                for p, types in mine.items():
                    self.assertLessEqual(types - {"null"}, rec[p] | {"null"} if "null" in rec[p] else rec[p], p)

    def test_a_list_on_the_recordings_and_the_demo_in_their_shape(self):  # #214: a list's issues and an issue's notes
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.settings import config as cfgmod
        from mycenter.sources import lists
        asked = demo.gl_list_requests(self.sc)
        recs = {r["request"]: r["answer"] for _, r in self.recs if r["use"] == "lists"}
        self.assertEqual(sorted(q for _, q in asked if q not in recs), [], "record these with bin/record.py gitlab")
        key = lambda p: re.sub(r"/projects/\d+/issues/\d+/notes", "/projects/{pid}/issues/{iid}/notes", p)
        lists._gl_last.clear()
        with mock.patch.object(connections.gitlab, "get", lambda conf, path, timeout=30: recs[key(path)]), \
                mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [{"url": "http://localhost"}] if kind == "gitlab" else []):
            got = lists.gitlab({"title": "Incidents", "match": {"gitlab": "project=" + self.sc["gitlab"]["project"] + "&labels=incident"}})
        incidents = [i for i in self.sc["gitlab"]["issues"] if "incident" in i["labels"]]
        self.assertEqual(sorted(i["title"] for i in got), sorted(i["title"] for i in incidents))
        self.assertTrue(any(i["last"] and i["last"]["text"].startswith("Update") for i in got), got)
        w = mock_gl(self.sc)
        for _, q in asked:
            with self.subTest(q):
                u = urllib.parse.urlsplit(q.replace("{pid}", "77").replace("{iid}", str(incidents[0]["iid"])))
                mine = w.gl_get(u.path, dict(urllib.parse.parse_qsl(u.query)))
                self.assertIsNotNone(mine)
                subset(self, mine, recs[q], "the real GitLab")

    def test_playing_on_the_demo_takes_the_row_away(self):  # CI-8, CI-10
        w = mock_gl(self.sc)
        manual = next(p["id"] for p in w.gl_all() if p["status"] == "manual")
        path = f"/api/v4/projects/{urllib.parse.quote(self.sc['gitlab']['project'], safe='')}/jobs/{manual * 10 + 2}/play"
        self.assertIsNotNone(w.gl_post(path))
        self.assertIsNone(w.gl_post(path), "once")
        got = gl_items(self.sc, lambda p: gl_demo_answer(w, p))
        self.assertNotEqual(got.get(self.sc["gitlab"]["default"]), "me")


def jk_expected(sc):
    """What the scenario means for my Jenkins builds (CI-5..CI-8): {branch: group}."""
    live, out = set(demo.jk_live_branches(sc)), {}
    from mycenter.sources.ci import jenkins as jk
    for job in sc["jenkins"]["jobs"].values():
        for br, chain in job.get("branches", {}).items():
            b, shared = chain[0], br in jk.SHARED
            if b.get("input"):
                out[br] = "me" if b.get("by") == "you" or br in live else "machine"
            elif b.get("result") in ("FAILURE", "UNSTABLE") and (br in live or b.get("by") == "you"):
                out[br] = "me" if not shared or b.get("prev") in (None, "SUCCESS") else "done"
            elif br in live or b.get("by") == "you":
                out[br] = "done"
    return out


def jk_items(sc, get, url="http://localhost:8080"):
    """The builds feed's items for Jenkins when it answers by get(path) (a recording or the demo's stand-in)."""
    from unittest import mock
    from mycenter.rules import builds as rules
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sources import builds
    from mycenter.sources.ci import jenkins as jk
    conn = {"url": url, "user": "you", "token": "$T", "jobs": sorted(sc["jenkins"]["jobs"])}
    with mock.patch.object(connections.jenkins, "get", lambda conf, path, timeout=30: get(path)):
        got = jk.ADAPTER.builds(conn, demo.jk_live_branches(sc))
    now = max(builds._epoch(b["finished"] or b["started"]) for b in got["builds"]) + 60
    items = builds.items_of(got["builds"], rules.me_names(got["me"], ["you@acme.example"]), demo.jk_live_branches(sc), [], now)
    return {i["branch"]: i["group"] for i in items}


class JenkinsCI(unittest.TestCase):
    """DEMO-12, CI-5..CI-8, CI-10, CI-11 for Jenkins: recorded from Jenkins LTS in a container (bin/record.py jenkins), as
    the user "you"."""

    def setUp(self):
        self.sc = scenario()
        self.recs = load("jenkins")
        self.assertTrue(self.recs, "no Jenkins recordings: run bin/record.py jenkins")
        self.by = {r["request"]: r["answer"] for _, r in self.recs if r["use"] != "approve"}

    def key(self, path):
        m = re.match(r"(.*/\d+/)(wfapi/|testReport/|logText/)(.*)$", path)
        if not m:
            return path
        return ("{failed}" if m[2] != "wfapi/" or m[3] == "describe" else "{build}") + m[2] + m[3]

    def answer(self, path):
        k = self.key(path)
        self.assertIn(k, self.by, "record it with bin/record.py jenkins")
        return self.by[k]

    def test_every_request_the_board_makes_has_a_recording(self):
        asked = {r for _, r in demo.jk_requests(self.sc)}
        self.assertEqual(sorted(asked - {r["request"] for _, r in self.recs}), [], "record these with bin/record.py jenkins")

    def test_on_the_recordings(self):
        self.assertEqual(jk_items(self.sc, self.answer), jk_expected(self.sc))

    def test_on_the_demo(self):
        w = mock_gl(self.sc)
        self.assertEqual(jk_items(self.sc, lambda p: jk_demo(w, p), w.base + "/jk"), jk_expected(self.sc))

    def test_fix_it_reads_what_failed_in_the_recordings(self):  # CI-11
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources.ci import jenkins as jk
        log = self.by[next(r for r in self.by if r.startswith("{failed}logText/"))]
        with mock.patch.object(connections.jenkins, "get", lambda conf, path, timeout=30: self.answer(path)), \
                mock.patch.object(connections.jenkins, "call", lambda conf, path, method="GET", timeout=30, headers=False:
                                  (log, {"X-Text-Size": str(len(log))}) if headers else log):
            d = jk.ADAPTER.details({"url": ""}, "payments/ledger-service#LED-31-partition#2", "")
        self.assertTrue(d["tests"] and d["log"] and d["problems"], d)
        self.assertNotIn("[Pipeline] }", d["log"])

    def test_the_demo_answers_in_the_recorded_shape(self):
        w = mock_gl(self.sc)
        from mycenter.sources.ci import jenkins as jk
        job = next(iter(self.sc["jenkins"]["jobs"]))
        main = jk.url_path({"url": w.base + "/jk"}, w.jk_builds(job, "main")[0]["url"])
        failed = jk.url_path({"url": w.base + "/jk"}, next(b for br in self.sc["jenkins"]["jobs"][job]["branches"] if br != "main"
                                                         for b in w.jk_builds(job, br)[:1])["url"])
        for name, r in sorted(self.recs, key=lambda x: x[1]["use"] == "approve"):
            if r["use"] == "approve" or "logText/" in r["request"]:
                continue  # text
            with self.subTest(name):
                got = jk_demo(w, r["request"].replace("{build}", main).replace("{failed}", failed))
                self.assertIsNotNone(got, r["request"])
                mine, real = shape(got), shape(r["answer"])
                self.assertEqual(sorted(p for p in mine if p not in real), [], "the demo gives fields the real Jenkins does not")
                for p, types in mine.items():
                    self.assertLessEqual(types - {"null"}, real[p] | {"null"} if "null" in real[p] else real[p], p)

    def test_answering_on_the_demo_takes_the_row_away(self):  # CI-8, CI-10
        w = mock_gl(self.sc)
        from mycenter.sources.ci import jenkins as jk
        job = next(iter(self.sc["jenkins"]["jobs"]))
        main = jk.url_path({"url": w.base + "/jk"}, w.jk_builds(job, "main")[0]["url"])
        self.assertIsNotNone(w.jk_post(jk.path_proceed(main, "Deploy")))
        self.assertIsNone(w.jk_post(jk.path_proceed(main, "Deploy")), "once")
        self.assertNotEqual(jk_items(self.sc, lambda p: jk_demo(w, p), w.base + "/jk").get("main"), "me")


def jk_demo(world, path):
    u = urllib.parse.urlsplit(path)
    return world.jk_get(u.path, dict(urllib.parse.parse_qsl(u.query)))


BB_KINDS = [("dashboard", r"/rest/api/1\.0/dashboard/pull-requests"), ("activities", r"/pull-requests/\d+/activities"),
            ("merge", r"/pull-requests/\d+/merge$"), ("pr", r"/pull-requests/\d+$"), ("branch", r"/pull-requests\?at="),
            ("stats", r"/build-status/1\.0/commits/stats/"), ("builds", r"/build-status/1\.0/commits/[0-9a-f]+\?"),
            ("server", r"/application-properties$")]


def bb_kind(path):
    return next((k for k, rx in BB_KINDS if re.search(rx, path)), None)


class BitbucketServer(unittest.TestCase):
    """DEMO-12 (#188) for Bitbucket Server/Data Center: the board's own requests, recorded on the 8.19 LTS in a
    container (bin/record.py bitbucket: the scenario's pull requests, reviewers, a comment, approvals, a merge check of
    two approvals, build statuses), replayed into the board's code; the demo's Bitbucket answers each kind of request
    in the recorded shape."""
    CONF = {"url": "http://localhost:7990", "user": "you", "password": "recorded"}

    def setUp(self):
        self.recs = load("bitbucket")
        self.assertTrue(self.recs, "no recordings: run bin/record.py bitbucket")
        self.by = {r["request"]: r["answer"] for _, r in self.recs}

    def replay(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub

        def rest(conf, path, timeout=30):
            self.assertIn(path, self.by, "a request the board sends that has no recording: bin/record.py bitbucket")
            return self.by[path]
        return mock.patch.object(kbase, "rest", rest), mock.patch.object(kbitbucket.Bitbucket, "conf", lambda _self: self.CONF)

    def test_the_pull_requests_are_read_as_the_scenario_means(self):  # PR-1, PR-6, PR-7, CI-9
        from unittest import mock
        from mycenter.rules import turn
        from mycenter.sources import prs
        tr = turn.Rules.of({})
        tr.ask = None
        a, b = self.replay()
        with a, b, mock.patch.object(prs, "rules", lambda: {}):
            prs._bb_detail.clear()
            prs._merge_cache.clear()
            mine = {p["branch"]: p for p in prs._bb_collect("AUTHOR", "you", tr)}
            review = {p["branch"]: p for p in prs._bb_collect("REVIEWER", "you", tr)}
        for p in mine.values():
            p["category"], p["reasons"] = turn.my_pr(p, "you")
        for p in review.values():
            p["category"], p["reasons"] = turn.review(p, "you")
        retries = mine["PAY-412-gateway-retries"]
        self.assertEqual(retries["category"], "me")
        self.assertIn("maya", [w for t in retries["threads"] for w in [t["who"]]], "Maya's question waits for me (PR-1)")
        self.assertEqual({r["login"]: r["state"] for r in retries["reviewers"]}.get("leo"), "approved")
        driver = mine["PAY-398-pg-driver"]
        self.assertEqual(driver["checks"], "pending")
        self.assertTrue(driver["builds"] and driver["builds"][0]["state"] == "running", driver["builds"])  # CI-9
        self.assertEqual(review["LED-31-partition"]["category"], "me")

    def test_a_pull_request_by_its_branch_and_link(self):
        from mycenter.sessions import links
        from mycenter.sources import objects
        a, b = self.replay()
        with a, b:
            got = links._prs({"host": "bb", "project": "PAY", "repo": "payments-api"}, "PAY-412-gateway-retries")
            one = objects.pulls.one(got[0]["url"].replace("http://localhost:7990", "http://localhost:7990"))
        self.assertEqual(len(got), 1)
        self.assertEqual((one["state"], one["branch"]), ("OPEN", "PAY-412-gateway-retries"))

    def test_the_demo_answers_in_the_recorded_shape(self):
        import time as _t
        from mycenter.board import demo_mock
        sc = scenario()
        w = demo_mock.World(sc, _t.time(), "http://127.0.0.1:1")
        real: dict = {}
        for _, r in self.recs:
            k = bb_kind(r["request"])
            self.assertIsNotNone(k, r["request"])
            for p, t in shape(r["answer"]).items():
                real.setdefault(k, {}).setdefault(p, set()).update(t)
        paths = ["/rest/api/1.0/application-properties", "/rest/api/1.0/dashboard/pull-requests"]
        for p in sc["bitbucket"]["prs"]:
            base = f"/rest/api/1.0/projects/{p['project']}/repos/{p['repo']}/pull-requests"
            paths += [f"{base}/{p['id']}", f"{base}/{p['id']}/activities", f"{base}/{p['id']}/merge", base + "?at=refs/heads/" + p["branch"],
                      f"/rest/build-status/1.0/commits/stats/{w.sha(p)}", f"/rest/build-status/1.0/commits/{w.sha(p)}?limit=50"]
        for path in paths:
            u = urllib.parse.urlsplit(path)
            qs = dict(urllib.parse.parse_qsl(u.query))
            got = w.bb_get(u.path, {**qs, "role": "AUTHOR"} if "dashboard" in path else qs)
            k = bb_kind(path)
            with self.subTest(path):
                self.assertIsNotNone(got)
                mine, rec = shape(got), real[k]
                empty = [x for x in rec if x + "[]" not in rec and "list" in rec[x]]
                mine = {x: t for x, t in mine.items() if not any(x.startswith(e + "[]") for e in empty)}
                self.assertEqual(sorted(x for x in mine if x not in rec), [], "the demo gives fields the real Bitbucket does not")
                for x, types in mine.items():
                    if rec[x] == {"null"}:
                        continue
                    self.assertLessEqual(types - {"null"}, rec[x] | {"null"} if "null" in rec[x] else rec[x], x)


GT_KINDS = [("search", r"/repos/issues/search$"), ("reviews", r"/pulls/\d+/reviews$"), ("on_lines", r"/reviews/\d+/comments$"),
            ("comments", r"/issues/\d+/comments$"), ("status", r"/commits/[^/]+/status$"), ("pull", r"/pulls/\d+$"), ("pulls", r"/pulls$"),
            ("user", r"/api/v1/user$"), ("version", r"/api/v1/version$")]


def gt_kind(path):
    return next((k for k, rx in GT_KINDS if re.search(rx, path.split("?")[0])), None)


class Gitea(unittest.TestCase):
    """DEMO-12 (#223) for Gitea and Forgejo: the board's own requests, recorded on Gitea in a container (bin/record.py
    gitea: the scenario's pull requests, a review asked, changes asked with a comment on a line, commit statuses),
    replayed into the board's code; the demo's Gitea answers each kind of request in the recorded shape."""
    CONF = {"url": "http://localhost:3000", "token": "recorded"}

    def setUp(self):
        self.recs = load("gitea")
        self.assertTrue(self.recs, "no recordings: run bin/record.py gitea")
        self.by = {r["request"]: r["answer"] for _, r in self.recs}

    def replay(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.settings import config as cfgmod

        def get(_self, conf, path, timeout=30):
            self.assertIn(path, self.by, "a request the board sends that has no recording: bin/record.py gitea")
            return self.by[path]
        return mock.patch.object(kgitea.Gitea, "get", get), mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [self.CONF] if kind == "gitea" else [])

    def test_the_pull_requests_are_read_as_the_scenario_means(self):  # PR-1, PR-5, PR-6, PR-7
        from unittest import mock
        from mycenter.rules import turn
        from mycenter.sources import prs
        tr = turn.Rules.of({})
        tr.ask = None
        a, b = self.replay()
        with a, b, mock.patch.object(prs, "rules", lambda: {}):
            prs._gt_cache.clear()
            mine, review, errors = prs._poll_gt({}, tr)
        self.assertEqual(errors, [])
        sc = {p["branch"]: p for p in scenario()["gitea"]["prs"]}
        self.assertEqual(sorted(p["branch"] for p in mine + review), sorted(sc))
        runbook = next(p for p in mine if p["branch"] == "DOCS-19-payments-runbook")
        self.assertEqual((runbook["category"], [r["code"] for r in runbook["reasons"]][:2]), ("me", ["changes", "threads"]))
        self.assertEqual(runbook["threads"][0]["who"], "aiko")
        rota = next(p for p in review if p["branch"] == "DOCS-21-holiday-rota")
        self.assertEqual((rota["category"], rota["checks"], rota["builds"][0]["state"]), ("me", "pending", "running"))

    def test_a_pull_request_by_its_branch_and_link(self):
        from mycenter.sessions import links
        from mycenter.sources import objects
        a, b = self.replay()
        with a, b:
            got = links._prs({"host": "gt", "owner": "acme", "repo": "runbooks", "path": "acme/runbooks", "base": "http://localhost:3000"},
                             "DOCS-19-payments-runbook")
            one = objects.pulls.one(got[0]["url"])
        self.assertEqual(len(got), 1)
        self.assertEqual((one["state"], one["branch"], one["author"]), ("OPEN", "DOCS-19-payments-runbook", "you"))

    def test_the_demo_answers_in_the_recorded_shape(self):
        import time as _t
        from mycenter.board import demo_mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        sc = scenario()
        w = demo_mock.World(sc, _t.time(), "http://127.0.0.1:1")
        real: dict = {}
        for _, r in self.recs:
            k = gt_kind(r["request"])
            self.assertIsNotNone(k, r["request"])
            for p, t in shape(r["answer"]).items():
                real.setdefault(k, {}).setdefault(p, set()).update(t)
        g = connections.gitea
        paths = ["/api/v1/version", "/api/v1/user"] + [g.search(r) for r in ("author", "reviewer", "reviewed")]
        for p in sc["gitea"]["prs"]:
            o, r = p["repo"].split("/")
            paths += [g.pull(o, r, p["number"]), g.reviews(o, r, p["number"]), g.comments(o, r, p["number"]), g.status(o, r, w.gt_sha(p)),
                      g.branch_pulls(o, r)] + [g.review_comments(o, r, p["number"], 700 + k) for k, v in enumerate(p.get("reviews", []))
                                              if v.get("comments")]
        for path in paths:
            u = urllib.parse.urlsplit(path)
            got = w.gt_get(u.path, dict(urllib.parse.parse_qsl(u.query)))
            k = gt_kind(path)
            with self.subTest(path):
                self.assertIsNotNone(got)
                mine, rec = shape(got), real[k]
                empty = [x for x in rec if x + "[]" not in rec and "list" in rec[x]]
                mine = {x: t for x, t in mine.items() if not any(x.startswith(e + "[]") for e in empty)}
                self.assertEqual(sorted(x for x in mine if x not in rec), [], "the demo gives fields the real Gitea does not")
                for x, types in mine.items():
                    if rec[x] == {"null"}:
                        continue
                    self.assertLessEqual(types - {"null"}, rec[x] | {"null"} if "null" in rec[x] else rec[x], x)
        states = values([r["answer"] for _, r in self.recs if gt_kind(r["request"]) == "reviews"], "state")
        self.assertLessEqual(values([w.gt_get(urllib.parse.urlsplit(q).path, {}) for q in paths if gt_kind(q) == "reviews"], "state"),
                             states | {"APPROVED", "COMMENT"}, "review states Gitea has")


def gt_ci_items(sc, answer):
    """The builds feed's items for Gitea Actions when the server answers by answer(path): {(workflow name, branch): group}."""
    from unittest import mock
    from mycenter.rules import builds as rules
    from mycenter.services import connections
    from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
    from mycenter.sources import builds
    from mycenter.sources.ci import gitea
    live = demo.gt_live_repos(sc)
    with mock.patch.object(connections.gitea, "get", lambda conf, path, timeout=30: answer(path)):
        got = gitea.ADAPTER.builds({"url": "http://localhost:3000", "token": "$T"}, [], live)
    now = max(builds._epoch(b["finished"] or b["started"]) for b in got["builds"]) + 60
    items = builds.items_of(got["builds"], rules.me_names(got["me"]), [b for _, b in live], [], now)
    return {(i["title"], i["branch"]): i["group"] for i in items}


class GiteaActions(unittest.TestCase):
    """DEMO-12, CI-5, CI-6, CI-11 for Gitea Actions (#223): recorded on Gitea with an act_runner in containers
    (bin/record.py gitea): the default branch's runs by another, my session branch's failed tests and passed build."""
    WANT = {("Tests", "PAY-420-retry-count"): "me", ("Build", "PAY-420-retry-count"): "done"}

    def setUp(self):
        self.sc = scenario()
        self.recs = load("gitea-ci")
        self.assertTrue(self.recs, "no Gitea Actions recordings: run bin/record.py gitea")
        self.by = {r["request"]: r["answer"] for _, r in self.recs}

    def answer(self, path):
        key = re.sub(r"/actions/runs/\d+/jobs", "/actions/runs/{run}/jobs", re.sub(r"/actions/jobs/\d+/logs", "/actions/jobs/{job}/logs", path))
        self.assertIn(key, self.by, "record it with bin/record.py gitea")
        return self.by[key]

    def test_every_request_the_board_makes_has_a_recording(self):
        asked = {r for _, r in demo.gt_ci_requests(self.sc)}
        self.assertEqual(sorted(asked - set(self.by)), [], "record these with bin/record.py gitea")

    def test_on_the_recordings(self):
        self.assertEqual(gt_ci_items(self.sc, self.answer), self.WANT)

    def test_on_the_demo(self):
        w = mock_gl(self.sc)
        self.assertEqual(gt_ci_items(self.sc, lambda p: w.gt_get(urllib.parse.urlsplit(p).path, dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(p).query)))),
                         self.WANT)

    def test_fix_it_reads_what_failed_in_the_recordings(self):  # CI-11
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources.ci import gitea
        with mock.patch.object(connections.gitea, "get", lambda conf, path, timeout=30: self.answer(path)), \
                mock.patch.object(connections.gitea, "call", lambda conf, path, timeout=30: self.answer(path)):
            d = gitea.ADAPTER.details({"url": ""}, "7", self.sc["gitea"]["actions"]["repo"])
        self.assertEqual((d["jobs"][0]["name"], d["problems"]), ("unit", ["unit: step Run the tests failed"]))
        self.assertIn("Failure - Main Run the tests", d["log"])
        self.assertNotIn("Cleaning up container", d["log"], "cut where the runner cleans up")
        self.assertNotRegex(d["log"], r"(?m)^\d{4}-\d\d-\d\dT", "the log without the times")

    def test_the_demo_answers_in_the_recorded_shape(self):
        w = mock_gl(self.sc)
        a = self.sc["gitea"]["actions"]
        failed = next(r["id"] for r in a["runs"] if r.get("conclusion") == "failure")
        for name, r in self.recs:
            with self.subTest(name):
                u = urllib.parse.urlsplit(r["request"].replace("{run}", str(failed)).replace("{job}", str(failed * 10)))
                got = w.gt_get(u.path, dict(urllib.parse.parse_qsl(u.query)))
                self.assertIsNotNone(got, r["request"])
                if isinstance(r["answer"], str):
                    self.assertIsInstance(got, str)
                    self.assertRegex(got.splitlines()[0], r"^\d{4}-\d\d-\d\dT[\d:]+\.\d{7}Z ", "a time before each line, as Gitea's")
                    continue
                subset(self, got, r["answer"], "the real Gitea")
                self.assertLessEqual(values(got, "status") | values(got, "conclusion"),
                                     set().union(*(values(x["answer"], "status") | values(x["answer"], "conclusion") for _, x in self.recs
                                                   if not isinstance(x["answer"], str))) | {"failure", "in_progress", "queued"})


JR_KINDS = [("search", r"/rest/api/2/search\?"), ("issue", r"/rest/api/2/issue/[A-Z]+-\d+"), ("project", r"/rest/api/2/project$"),
            ("myself", r"/rest/api/2/myself$"), ("field", r"/rest/api/2/field$"), ("filters", r"/rest/api/2/filter/favourite$"),
            ("boards", r"/rest/agile/1\.0/board\?"), ("config", r"/rest/agile/1\.0/board/\d+/configuration$"),
            ("sprint", r"/rest/agile/1\.0/board/\d+/sprint"), ("board", r"/rest/agile/1\.0/board/\d+$")]


def jr_kind(path):
    return next((k for k, rx in JR_KINDS if re.search(rx, path.split("?")[0] + ("?" if "?" in path else ""))), None)


class JiraDataCenter(unittest.TestCase):
    """DEMO-12 (#188) for Jira Data Center: the board's own requests, recorded on the 9.12 LTS in a container
    (bin/record.py jira: the setup wizard passed, a scrum project with a board and an active sprint, issues assigned to
    and reported by "you", comments that mention "you"), replayed into the board's code; the demo's Jira answers each
    kind of request in the recorded shape."""
    INST = {"url": "http://localhost:8080", "user": "you", "password": "recorded"}

    def setUp(self):
        self.recs = load("jira")
        self.assertTrue(self.recs, "no recordings: run bin/record.py jira")
        self.by = {r["request"]: r["answer"] for _, r in self.recs}

    def replay(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.settings import config as cfgmod

        def rest(conf, path, timeout=30):
            self.assertIn(path, self.by, "a request the board sends that has no recording: bin/record.py jira")
            return self.by[path]
        return (mock.patch.object(kbase, "rest", rest),
                mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [self.INST] if kind == "jira" else []))

    def board(self):
        return int(re.search(r"/board/(\d+)/sprint", next(r for r in self.by if "/sprint" in r))[1])

    def test_the_tasks_and_the_sprint(self):
        from mycenter.sources import tasks
        a, b = self.replay()
        with a, b:
            mine = tasks._jira({"source": "jira", "show": "mine"}, 50)
            sprint = tasks._jira({"source": "jira", "show": "sprint", "board": self.board()}, 50)
        keys = lambda g: [i["key"] for i in g["issues"]]
        self.assertTrue(keys(mine) and all(k.startswith("PAY-") for k in keys(mine)), mine)
        self.assertTrue(keys(sprint) and sprint["sprint"], sprint)  # the active sprint's name and its issues of mine

    def test_the_jira_list_and_the_choices(self):
        from mycenter.sources import choices, lists
        a, b = self.replay()
        with a, b:
            got = lists.jira(lists.jira_preset({}))
            out, errors = [], []
            choices._jira(out, errors)
        items = got.get("items") if isinstance(got, dict) else got
        self.assertTrue(items, got)
        self.assertEqual(errors, [])
        self.assertTrue(any(c.get("kind") == "board" or "board" in json.dumps(c.get("group") or {}) for c in out), out)

    def test_the_demo_answers_in_the_recorded_shape(self):
        import time as _t
        from mycenter.board import demo_mock
        sc = scenario()
        w = demo_mock.World(sc, _t.time(), "http://127.0.0.1:1")
        real: dict = {}
        for _, r in self.recs:
            k = jr_kind(r["request"])
            self.assertIsNotNone(k, r["request"])
            for p, t in shape(r["answer"]).items():
                real.setdefault(k, {}).setdefault(p, set()).update(t)
        sp = sc["jira"].get("sprint") or {}
        key = sc["jira"]["issues"][0]["key"]
        paths = ["/rest/api/2/myself", "/rest/api/2/project", f"/rest/api/2/issue/{key}?fields=summary,status,issuetype,description,assignee,components",
                 "/rest/api/2/search?" + urllib.parse.urlencode({"jql": "assignee = currentUser()", "fields": "summary,status"}),
                 "/rest/agile/1.0/board?projectKeyOrId=PAY&maxResults=5", f"/rest/agile/1.0/board/{sp.get('board', 1)}/configuration",
                 f"/rest/agile/1.0/board/{sp.get('board', 1)}/sprint?state=active"]
        for path in paths:
            u = urllib.parse.urlsplit(path)
            got = w.jira_get(u.path, dict(urllib.parse.parse_qsl(u.query)))
            k = jr_kind(path)
            with self.subTest(path):
                self.assertIsNotNone(got)
                mine, rec = shape(got), real[k]
                empty = [x for x in rec if x + "[]" not in rec and "list" in rec[x]]
                mine = {x: t for x, t in mine.items() if not any(x.startswith(e + "[]") for e in empty)}
                self.assertEqual(sorted(x for x in mine if x not in rec), [], "the demo gives fields the real Jira does not")
                for x, types in mine.items():
                    if rec[x] == {"null"}:
                        continue
                    self.assertLessEqual(types - {"null"}, rec[x] | {"null"} if "null" in rec[x] else rec[x], x)


class LinearSchema(unittest.TestCase):
    """DEMO-12 (#188) for Linear: no sandbox to record answers in, so its published GraphQL schema is the record
    (bin/record.py linear-schema cuts it to the types the board's queries reach): every query of the board asks only
    what the schema has, and the demo answers each as the schema says (no field not asked, the types, no null where
    the schema forbids it)."""

    def setUp(self):
        import graphql_shape
        self.g = graphql_shape
        with open(os.path.join(REC, "linear", "schema.json"), encoding="utf-8") as f:
            self.schema = json.load(f)["fields"]
        import sys
        sys.path.insert(0, os.path.join(ROOT, "bin"))
        import record
        self.queries = record.linear_queries()

    def test_the_boards_queries_ask_only_what_linear_has(self):
        for name, q in self.queries.items():
            with self.subTest(name):
                self.assertEqual(self.g.check_query(q, self.schema), [], "re-record with bin/record.py linear-schema if the query changed")

    def test_the_demo_answers_as_the_schema_says(self):
        import time as _t
        from mycenter.board import demo_mock
        w = demo_mock.World(scenario(), _t.time(), "http://127.0.0.1:1")
        for name in ("inbox", "check"):
            with self.subTest(name):
                q = self.queries[name]
                self.assertEqual(self.g.check_answer(w.linear(q)["data"], q, self.schema), [])

    def test_the_check_sees_a_wrong_answer(self):  # the check itself: a field not asked, a wrong type, a forbidden null
        q = self.queries["check"]
        bad = self.g.check_answer({"viewer": {"name": 3, "id": "x"}, "organization": None}, q, self.schema)
        self.assertEqual(sorted(b.split(":")[0] for b in bad), ["data.organization", "data.viewer.id", "data.viewer.name"])


def subset(test, mine, real, what):
    """DEMO-12: the demo's answer gives no key the real one lacks, with its types (a list left empty in the real one,
    or a value that is null there, says nothing of what goes in it)."""
    mine, rec = shape(mine), shape(real)
    empty = [x for x in rec if x + "[]" not in rec and "list" in rec[x]]
    mine = {x: t for x, t in mine.items() if not any(x.startswith(e + "[]") for e in empty)}
    test.assertEqual(sorted(x for x in mine if x not in rec), [], f"the demo gives fields {what} does not")
    for x, types in mine.items():
        if rec[x] != {"null"}:
            test.assertLessEqual(types - {"null"}, rec[x] | {"null"} if "null" in rec[x] else rec[x], x)


def world():
    import time as _t
    from mycenter.board import demo_mock
    return demo_mock.World(scenario(), _t.time(), "http://127.0.0.1:1")


class SlackMethods(unittest.TestCase):
    """DEMO-12 (#188) for Slack: no workspace of its own to record in, so each method's success answer is written from
    its reference page (its keys and types, made-up values: tests/recorded/slack); the demo answers each method the
    board calls with those keys and types only."""

    def test_the_demo_answers_each_method_as_slack_does(self):
        w, sc = world(), scenario()
        s = sc.get("slack", {})
        me = s.get("me", "U0YOU")
        dm = (s.get("dms") or [{}])[0].get("id", "D0")
        ch = (s.get("channels") or [{}])[0]
        root = (ch.get("messages") or [{}])[0]
        asks = {"auth.test": {}, "users.info": {"user": me}, "conversations.list": {"types": "im,mpim"},
                "conversations.history": {"channel": dm}, "search.messages": {"query": f"<@{me}> after:2026-01-01"},
                "conversations.replies": {"channel": ch.get("id"), "ts": f"{w.t(root['at']):.6f}" if root.get("at") else ""}}
        for _, r in load("slack"):
            with self.subTest(r["request"]):
                got = w.slack(r["request"], asks[r["request"]])
                self.assertTrue(got.get("ok"), got)
                subset(self, got, r["answer"], "Slack's reference")


class ExchangeEWS(unittest.TestCase):
    """DEMO-12 (#188) for Exchange: no server to record, so the structure of EWS's success answers is taken from
    Microsoft's reference pages (tests/recorded/exchange/contract.json): the demo answers each operation the board
    sends inside that envelope, and its folders, items and mailboxes hold only elements those pages show."""

    def setUp(self):
        with open(os.path.join(REC, "exchange", "contract.json"), encoding="utf-8") as f:
            self.c = json.load(f)

    def ops(self):
        from mycenter.board import demo
        import time as _t
        now = _t.time()
        span = lambda a, b: f'<m:CalendarView StartDate="{demo.iso(now + a)[:19]}Z" EndDate="{demo.iso(now + b)[:19]}Z"/>'
        return {"GetFolder": '<m:GetFolder><m:FolderIds><t:DistinguishedFolderId Id="calendar"/></m:FolderIds></m:GetFolder>',
                "ResolveNames": "<m:ResolveNames><m:UnresolvedEntry>you</m:UnresolvedEntry></m:ResolveNames>",
                "FindItem": '<m:FindItem><m:ParentFolderIds><t:DistinguishedFolderId Id="inbox"/></m:ParentFolderIds></m:FindItem>',
                "FindItem calendar": f'<m:FindItem>{span(-86400, 2 * 86400)}<m:ParentFolderIds><t:DistinguishedFolderId Id="calendar"/></m:ParentFolderIds></m:FindItem>',
                "GetItem": '<m:GetItem><m:ItemIds><t:ItemId Id="mail-0"/><t:ItemId Id="cal-0"/></m:ItemIds></m:GetItem>'}

    def test_the_demo_answers_inside_ews_envelope_with_documented_elements(self):
        import xml.etree.ElementTree as ET
        w, c = world(), self.c
        local = lambda e: e.tag.rsplit("}", 1)[-1]
        seen = 0
        for name, body in self.ops().items():
            op = name.split()[0]
            with self.subTest(name):
                root = ET.fromstring(w.ews(body))
                resp = [e for e in root.iter() if local(e) == op + "ResponseMessage"]
                self.assertEqual(len(resp), 1)
                self.assertEqual(resp[0].get("ResponseClass"), "Success")
                self.assertEqual([x.text for x in resp[0] if local(x) == "ResponseCode"], ["NoError"])
                box = [x for x in resp[0] if local(x) == c["container"][op]]
                self.assertEqual(len(box), 1, c["container"][op])
                for e in box[0].iter():
                    tag, kids = local(e), [local(k) for k in e]
                    for a in c["attributes"].get(tag, []):
                        if tag != "RootFolder":
                            self.assertIn(a, e.attrib, f"{tag} without {a}")
                    allowed = {"Message": c["message_children"], "CalendarItem": c["calendar_children"], "Mailbox": c["mailbox_children"],
                               **{f: c["folder_children"] for f in c["folders"]}}.get(tag)
                    if allowed is not None:
                        seen += 1
                        self.assertEqual(sorted(set(kids) - set(allowed)), [], f"{tag}: elements EWS's pages do not show")
        self.assertGreater(seen, 5)


class ICalendar(unittest.TestCase):
    """DEMO-12 (#188) for iCal: the demo's calendar is an iCalendar file as RFC 5545 makes it (CRLF lines folded at 75
    octets, BEGIN and END in pairs, VERSION and PRODID in the calendar, UID, DTSTAMP and DTSTART in each event)."""

    def test_the_demo_calendar_follows_rfc_5545(self):
        text = world().ics()
        self.assertTrue(text.endswith("\r\n"))
        lines = text.split("\r\n")[:-1]
        self.assertFalse([x for x in lines if "\n" in x or "\r" in x], "lines end with CRLF only")
        self.assertFalse([x for x in lines if len(x.encode()) > 75], "lines folded at 75 octets")
        unfolded = []
        for x in lines:
            if x[:1] in (" ", "\t"):
                unfolded[-1] += x[1:]
            else:
                unfolded.append(x)
        stack, events, cal = [], [], {}
        for x in unfolded:
            k, _, v = x.partition(":")
            if k == "BEGIN":
                stack.append((v, {}))
            elif k == "END":
                kind, props = stack.pop()
                self.assertEqual(kind, v, "BEGIN and END in pairs")
                (events.append(props) if kind == "VEVENT" else cal.update(props) if kind == "VCALENDAR" else None)
            elif stack:
                stack[-1][1][k.split(";")[0]] = v
        self.assertEqual(stack, [])
        self.assertEqual(cal.get("VERSION"), "2.0")
        self.assertTrue(cal.get("PRODID"))
        self.assertTrue(events)
        for e in events:
            self.assertLessEqual({"UID", "DTSTAMP", "DTSTART"}, set(e), e)


class JiraCloud(unittest.TestCase):
    """DEMO-12 (#188) for Jira Cloud: the board's Cloud path (search through /rest/api/3/search/jql, people by
    accountId) recorded on a free Cloud site (bin/record.py jira-cloud: a scrum project with an active sprint, the
    scenario's first issues; the site as acme.atlassian.net, its one person made up) and replayed into the board's
    code."""
    INST = {"url": "https://acme.atlassian.net", "user": "you@acme.example", "password": "recorded"}

    def setUp(self):
        self.recs = load("jira-cloud")
        self.assertTrue(self.recs, "no recordings: run bin/record.py jira-cloud")
        self.by = {r["request"]: r["answer"] for _, r in self.recs}

    def replay(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.settings import config as cfgmod

        def rest(conf, path, timeout=30):
            self.assertIn(path, self.by, "a request the board sends that has no recording: bin/record.py jira-cloud")
            return self.by[path]
        return (mock.patch.object(kbase, "rest", rest),
                mock.patch.object(cfgmod, "sources", lambda kind, cfg=None: [self.INST] if kind == "jira" else []))

    def test_the_cloud_path(self):
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        from mycenter.sources import choices, lists, tasks
        self.assertTrue(connections.jira.cloud(self.INST))
        self.assertFalse([r for r in self.by if r.startswith("/rest/api/2/search")], "Cloud searches through /rest/api/3/search/jql")
        board = int(re.search(r"/board/(\d+)/sprint", next(r for r in self.by if "/sprint" in r))[1])
        a, b = self.replay()
        with a, b:
            mine = tasks._jira({"source": "jira", "show": "mine"}, 50)
            sprint = tasks._jira({"source": "jira", "show": "sprint", "board": board}, 50)
            got = lists.jira(lists.jira_preset({}))
            out, errors = [], []
            choices._jira(out, errors)
            me = connections.jira.user_id(connections.jira.get(self.INST, "/rest/api/2/myself"))
        self.assertTrue(mine["issues"] and all(i["key"].startswith("PAY-") for i in mine["issues"]), mine)
        self.assertTrue(sprint["issues"] and sprint["sprint"], sprint)
        self.assertTrue(got.get("items") if isinstance(got, dict) else got, got)
        self.assertEqual(errors, [])
        self.assertTrue(me.startswith("557058:"), "a person on Cloud is an accountId")


class Bitbucket11(unittest.TestCase):
    """#226 on a real Bitbucket 11 (bin/record.py bitbucket-11, its latest image): Basic authentication is off from the
    start; the board's check signs in with an HTTP access token (Bearer), learns who it is from X-AUSERNAME, and with a
    user and password says the server wants a token."""

    def replay(self):
        import email.message, io
        from unittest import mock
        recs = [r for _, r in load("bitbucket-11")]
        self.assertTrue(recs, "no recordings: run bin/record.py bitbucket-11")

        def urlopen(req, *a, **k):
            auth = (req.headers.get("Authorization") or "").split(" ")[0]
            path = req.full_url.split("://", 1)[1].split("/", 1)[1]
            r = next((x for x in recs if x["request"] == "/" + path and x["auth"] == auth), None)
            self.assertIsNotNone(r, (path, auth))
            h = email.message.Message()
            if r["user"]:
                h["X-AUSERNAME"] = r["user"]
            body = json.dumps(r["answer"]).encode()
            if r["status"] >= 400:
                raise urllib.error.HTTPError(req.full_url, r["status"], "", h, io.BytesIO(body))
            resp = mock.MagicMock()
            resp.__enter__.return_value = resp
            resp.headers, resp.status = h, r["status"]
            resp.read.return_value = body
            resp.__iter__ = lambda _: iter([body])
            return resp
        return mock.patch("urllib.request.urlopen", urlopen)

    def test_a_token_signs_in_and_basic_is_told_to_take_one(self):
        import urllib.error  # noqa: F401  the replay raises it
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub
        with self.replay(), mock.patch.dict(os.environ, {"BB_TOKEN": "recorded"}):
            ok = connections.bitbucket.test({"url": "http://localhost:7990", "token": "$BB_TOKEN"})
            no = connections.bitbucket.test({"url": "http://localhost:7990", "user": "admin", "password": "recorded"})
        self.assertEqual(ok, {"ok": True, "detail": "Bitbucket 11.0.0 · admin"})
        self.assertFalse(no["ok"])
        self.assertIn("Basic Authentication has been disabled", no["detail"])
        self.assertIn("HTTP access token", no["detail"])


class GitHubObjects(unittest.TestCase):
    """DEMO-12 (#188) for GitHub's pull requests, issues and projects: the board's own calls of gh, recorded in the
    sandbox repository (bin/record.py github-objects, by hand: a pull request of the release branch with a comment and
    a review thread, an issue that mentions its owner, a project with both), replayed here into the board's code; the
    demo's gh answers the same calls in their shape."""

    def setUp(self):
        self.recs = load("github-objects")
        self.assertTrue(self.recs, "no recordings: run bin/record.py github-objects")
        self.by = {json.dumps(r["args"]): r["answer"] for _, r in self.recs}

    def replay(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.services.kinds import base as kbase, bitbucket as kbitbucket, gitea as kgitea, github as kgithub

        def run(_self, args, timeout=60, conf=None):
            key = json.dumps(list(args))
            self.assertIn(key, self.by, "a call the board makes that has no recording: bin/record.py github-objects")
            a = self.by[key]
            return a if isinstance(a, str) else json.dumps(a)
        return mock.patch.object(kgithub.GitHub, "run", run), mock.patch.object(kgithub.GitHub, "cli", lambda _self, conf=None: "gh")

    def test_my_pull_request_is_read_as_the_board_means(self):  # PR-1, PR-6, CI-9
        from mycenter.rules import turn
        from mycenter.sources import prs
        tr = turn.Rules.of({})
        tr.ask = None
        a, b = self.replay()
        with a, b, mock_prs_rules(prs):
            mine = prs._gh_collect("is:pr is:open author:@me archived:false", "author", "you", tr)
        p = next(x for x in mine if x["branch"] == "release-3.2")
        self.assertEqual((p["key"], p["checks"]), (f"gh:acme/payments-sdk#{p['id']}", "failed"))
        self.assertTrue(any(c["state"] == "failed" and c["url"] for c in p["builds"]), p["builds"])  # CI-9: the red check, its link
        self.assertGreaterEqual(p["comments"], 1)
        self.assertEqual(p["threads"], [], "my own words wait for nobody (PR-1)")

    def test_issues_lists_and_projects(self):
        from mycenter.sources import ghprojects, issues, objects
        a, b = self.replay()
        with a, b:
            found = objects.github.query(issues.DEFAULT_QUERY, 100, conversation=True)
            listed = objects.github.query("repo:acme/payments-sdk is:open sort:updated-desc", 30, conversation=True)
            mine = ghprojects.mine()
            n = mine[0]["number"]
            items = ghprojects.items(f"you/{n}")
        self.assertTrue(any("retry policy" in (i.get("title") or "") for i in found), found)
        self.assertGreaterEqual(len(listed), 2)  # the issue and the pull request
        self.assertEqual([m["title"] for m in mine], ["payments-sdk board"])
        self.assertEqual(sorted(i["type"] for i in items["items"]), ["ISSUE", "PULL_REQUEST"])
        self.assertEqual({i["status"] for i in items["items"]}, {"Todo"})  # the project's Status field

    def test_a_pull_request_by_its_link_and_by_a_branch(self):  # CARD-12, a session's card
        from mycenter.sessions import links
        from mycenter.sources import objects
        n = next(r["args"][-1] for _, r in self.recs if "pullRequest(number" in " ".join(r["args"]))
        a, b = self.replay()
        with a, b:
            one = objects.pulls.one(f"https://github.com/acme/payments-sdk/pull/{n.split('=')[1]}")
            got = links._prs({"host": "gh", "owner": "acme", "repo": "payments-sdk"}, "release-3.2")
        self.assertEqual((one["state"], one["branch"]), ("OPEN", "release-3.2"))
        self.assertEqual([p["label"] for p in got], [f"payments-sdk#{n.split('=')[1]}"])

    def test_the_demo_answers_in_the_recorded_shape(self):
        gh = mock_gh(scenario())
        asked = 0
        for name, r in self.recs:
            out, code = gh.run(r["args"])
            if code or not out.strip() or isinstance(r["answer"], str):
                continue  # a call the demo does not answer (issues, projects: none in its world)
            got = json.loads(out)
            if got in ({"data": {}}, {"data": {"search": {"nodes": []}}}):
                continue
            asked += 1
            with self.subTest(name):
                mine, real = shape(got), shape(r["answer"])
                # a list the sandbox left empty (no review by another person: the owner cannot review their own pull
                # request) says nothing of its items: the demo's there are not checked
                empty = [p for p in real if p + "[]" not in real and "list" in real[p]]
                mine = {p: t for p, t in mine.items() if not any(p.startswith(e + "[]") for e in empty)}
                self.assertEqual(sorted(p for p in mine if p not in real), [], "the demo gives fields the real GitHub does not")
                for p, types in mine.items():
                    if real[p] == {"null"}:
                        continue  # null in the sandbox (no review decision there): its type is not known
                    self.assertLessEqual(types - {"null"}, real[p] | {"null"} if "null" in real[p] else real[p], p)
        self.assertGreaterEqual(asked, 3)  # the pull requests' search, their checks, one by its link


def mock_prs_rules(prs):
    from unittest import mock
    return mock.patch.object(prs, "rules", lambda: {})


class Privacy(unittest.TestCase):
    """DEMO-12, SEC-12: a recording holds no name, mail or host of a real person or organization."""

    def test_recordings_hold_only_made_up_people_and_local_hosts(self):
        for p in glob.glob(os.path.join(REC, "**", "*.json"), recursive=True):
            with self.subTest(os.path.relpath(p, REC)):
                with open(p, encoding="utf-8") as f:
                    text = f.read()
                text = re.sub(r'\n "source": "[^"]*",', "", text)  # where a published record came from (a vendor's page)
                text = re.sub(r'\n "pages": \{[^}]*\},', "", text)
                hosts = set(re.findall(r"https?://([^/\"\s:]+)", text))
                # GitHub's own hosts: the platform, and its blog a runner's warning links to
                own = {"github.com", "api.github.com", "github.blog"} if p.startswith(os.path.join(REC, "github")) else set()  # github-objects too
                own |= {"acme.atlassian.net"} if p.startswith(os.path.join(REC, "jira-cloud")) else set()  # the made-up Cloud site
                self.assertLessEqual(hosts, {"localhost", "127.0.0.1", "tc"} | own, "only the recording's own server")
                mails = [m for m in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
                         if m != "1000001+you@users.noreply.github.com" and not m.endswith("@acme.example") and m != "git@localhost"]
                self.assertEqual(mails, [], "no mail addresses but the made-up people's (acme.example, GitHub's noreply one)")
                if own:
                    # the scenario's repositories, and GitHub's own (actions/...: the runner's images) a job's log names
                    self.assertNotRegex(text, r"github\.com/(?!acme/|actions/|\.extraheader|users/you/projects/)", "only the scenario's repositories")
                self.assertNotRegex(text.lower(), r"openway|ershov|fishinitself")


if __name__ == "__main__":
    unittest.main()
