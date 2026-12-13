"""DEMO-12: the demo answers as the real systems do. Real answers are recorded in tests/recorded/<system>/ by
bin/record.py; here the board's parser runs on them, and the demo's stand-in's answer to the same request is checked
against them: no field the real one lacks, the same types, only states the real one has."""
import glob, json, os, re, unittest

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


class Privacy(unittest.TestCase):
    """DEMO-12: a recording holds no name, mail or host of a real person or organization."""

    def test_recordings_hold_only_made_up_people_and_local_hosts(self):
        for p in glob.glob(os.path.join(REC, "**", "*.json"), recursive=True):
            with self.subTest(os.path.relpath(p, REC)):
                with open(p, encoding="utf-8") as f:
                    text = f.read()
                hosts = set(re.findall(r"https?://([^/\"\s:]+)", text))
                self.assertLessEqual(hosts, {"localhost", "127.0.0.1", "tc"}, "only the recording's own server")
                self.assertEqual(re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text), [], "no mail addresses")
                self.assertNotRegex(text.lower(), r"openway|ershov|fishinitself")


if __name__ == "__main__":
    unittest.main()
