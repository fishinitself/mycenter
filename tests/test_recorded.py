"""DEMO-12: the demo answers as the real systems do. Real answers are recorded in tests/recorded/<system>/ by
bin/record.py; here the board's parser runs on them, and the demo's stand-in's answer to the same request is checked
against them: no field the real one lacks, the same types, only states the real one has."""
import glob, json, os, re, unittest

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import demo, demo_cli
from mycenter.sessions import links

REC = os.path.join(ROOT, "tests", "recorded")
ENUMS = {"state", "status"}  # the fields whose values the board decides on


def load(system):
    out = []
    for p in sorted(glob.glob(os.path.join(REC, system, "*.json"))):
        with open(p, encoding="utf-8") as f:
            out.append((os.path.basename(p), json.load(f)))
    return out


def shape(x, path="", out=None):
    """Every key path of a JSON value with its type; a list's items share the path "[]"."""
    out = {} if out is None else out
    out.setdefault(path, set()).add(type(x).__name__ if x is not None else "null")
    if isinstance(x, dict):
        for k, v in x.items():
            shape(v, f"{path}.{k}", out)
    elif isinstance(x, list):
        for v in x:
            shape(v, path + "[]", out)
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
    return demo_cli.TC(sc, 0, "http://127.0.0.1:1")


class TeamCity(unittest.TestCase):
    """DEMO-12 for TeamCity: the build chains of a branch (sessions/links.py)."""

    def setUp(self):
        self.recs = load("teamcity")
        self.assertTrue(self.recs, "no TeamCity recordings: run bin/record.py teamcity")
        self.sc = scenario()

    def test_every_request_the_board_makes_has_a_recording(self):
        # the board asks one kind of request, by branch: each branch of the scenario's builds has its recording
        asked = {links.tc_builds_path(b) for b in self.sc["teamcity"]["builds"]}
        recorded = {r["request"] for _, r in self.recs}
        self.assertEqual(sorted(asked - recorded), [], "record these with bin/record.py teamcity")

    def test_the_parser_reads_the_recordings_as_the_scenario_means(self):
        for name, r in self.recs:
            with self.subTest(name):
                chain = self.sc["teamcity"]["builds"][r["branch"]]
                groups = links.tc_chains(r["answer"], "tc")
                self.assertEqual(len(groups), 1, "one chain per branch")
                g = groups[0]
                self.assertEqual(g["count"], len(chain))
                self.assertEqual(g["state"], "running" if any(b.get("state") == "running" for b in chain) else "finished")
                failed = sum(1 for b in chain if b.get("status") == "FAILURE" and b.get("state", "finished") == "finished")
                self.assertEqual((g["failed"], g["status"]), (failed, "FAILURE" if failed else "SUCCESS"))
                deps = {m["name"]: len(m["deps"]) for m in g["members"]}
                self.assertEqual(deps, {b["name"]: len(b.get("deps", [])) for b in chain})

    def test_the_demo_answers_in_the_recorded_shape(self):
        tc = mock_tc(self.sc)
        for name, r in self.recs:
            with self.subTest(name):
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
