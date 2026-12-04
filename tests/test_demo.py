"""DEMO-1..DEMO-5: the demo's world, built from demo/scenario.json, is what the board reads as Claude Code's own."""
import json, os, shutil, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import demo, recaps
from mycenter.sessions import core


class World(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        with open(demo.SCENARIO, encoding="utf-8") as f:
            self.sc = json.load(f)
        self.live = [s for s in self.sc["sessions"] if s.get("live")]
        self.now = time.time()
        self.w = demo.build(self.root, {s["id"]: 90001 + i for i, s in enumerate(self.live)}, now=self.now, home="/home/demo")

    def tearDown(self):
        shutil.rmtree(self.root)

    def sessions(self):
        idx = core.Index()
        idx.entries.clear()
        with mock.patch.object(core, "CLAUDE", self.w["claude"]), mock.patch.object(core, "alive", lambda pid: True), \
                mock.patch.object(core, "_proc", lambda pid: (None, 1)):
            return core.live_sessions(idx)

    def test_the_board_reads_it(self):  # DEMO-2: its sessions, their lanes as the scenario says
        got = {s["entry"]["id"]: (core.classify(s)[0], s["name"], s["entry"].get("color")) for s in self.sessions()}
        want = {s["id"]: ("busy" if s.get("state") == "busy" else None, s["name"], s.get("color")) for s in self.live}
        self.assertEqual(set(got), set(want))
        for sid, (lane, name, color) in want.items():
            self.assertEqual(got[sid][1:], (name, color))
            if lane:
                self.assertEqual(got[sid][0], lane)
        lanes = [v[0] for v in got.values()]
        self.assertIn("me", lanes)  # a question waits for me
        self.assertIn("done", lanes)

    def test_the_working_one_shows_its_step(self):
        busy = next(s for s in self.sessions() if s.get("status") == "busy")
        self.assertEqual(busy["entry"].get("pending_tool"), "Bash")

    def test_closed_ones_are_archived(self):  # closed sessions: transcripts, no registry entry
        files = [f for d, _, fs in os.walk(os.path.join(self.w["claude"], "projects")) for f in fs]
        self.assertEqual(len(files), len(self.sc["sessions"]))
        self.assertEqual(len(os.listdir(os.path.join(self.w["claude"], "sessions"))), len(self.live))

    def test_recaps_are_fresh(self):  # DEMO-4: of the sessions' last words, so no model is asked for them
        with open(os.path.join(self.w["data"], "recaps.json"), encoding="utf-8") as f:
            r = json.load(f)
        for s in self.sessions():
            sid = s["entry"]["id"]
            if s.get("status") != "busy":
                self.assertEqual(r["last"][sid]["sig"], recaps.sig_of(s["entry"]), s["name"])
                self.assertFalse(recaps.due(sid, recaps.sig_of(s["entry"]), False, self.now, r["last"]))
        with open(os.path.join(self.w["data"], "config.json"), encoding="utf-8") as f:
            self.assertIs(json.load(f)["radar"]["check"], False)

    def test_times_are_relative(self):
        self.assertEqual(demo.when("-1d2h30m", 100_000), 100_000 - 95_400)
        self.assertEqual(demo.when("+15m", 0), 900)
        with self.assertRaises(ValueError):
            demo.when("yesterday", 0)


class Alive(unittest.TestCase):
    """A live process is live and a gone one is not, on every OS (on Windows without sending it Ctrl+C)."""
    def test_alive(self):
        p = demo.stand_in()
        try:
            self.assertTrue(core.alive(p.pid))
        finally:
            p.terminate()
            p.wait()
        self.assertFalse(core.alive(p.pid))
        self.assertTrue(core.alive(os.getpid()))


class StandIn(unittest.TestCase):
    def test_no_terminal(self):  # DEMO-3: nothing the board does to it reaches a tab of the user's
        p = demo.stand_in()
        try:
            tty, _ = core._proc(p.pid)
            self.assertIsNone(tty)
            self.assertTrue(core.alive(p.pid))
        finally:
            p.terminate()
            p.wait()



class Sources(unittest.TestCase):
    """DEMO-6, DEMO-7: the demo's Jira, Bitbucket and calendar answer in the shapes the board reads; nothing real."""
    @classmethod
    def setUpClass(cls):
        from mycenter.board import demo_mock
        with open(demo.SCENARIO, encoding="utf-8") as f:
            cls.sc = json.load(f)
        cls.now = time.time()
        cls.srv, cls.base = demo_mock.serve(cls.sc, cls.now, 0)  # 0: any free port
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.w = demo_mock.World(cls.sc, cls.now, cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path):
        import urllib.request
        with urllib.request.urlopen(self.base + path, timeout=5) as r:
            return r.read().decode()

    def test_jira(self):
        me = json.loads(self.get("/jira/rest/api/2/myself"))
        self.assertEqual(me["name"], self.sc["jira"]["me"])
        mine = json.loads(self.get("/jira/rest/api/2/search?jql=" + "assignee%20%3D%20currentUser()%20AND%20resolution%20%3D%20Unresolved"))
        keys = [i["key"] for i in mine["issues"]]
        self.assertIn("PAY-420", keys)
        self.assertNotIn("DOCS-19", keys)  # done
        self.assertNotIn("MOB-218", keys)  # not mine
        one = json.loads(self.get("/jira/rest/api/2/issue/PAY-420?fields=comment&expand=changelog"))
        self.assertEqual(one["changelog"]["histories"][0]["items"][0], {"field": "assignee", "to": "you"})
        news = self.w.search("(comment ~ currentUser() OR assignee = currentUser()) AND updated >= -14d")
        self.assertIn("MOB-218", [i["key"] for _, i in news])  # an OR: no filter by assignee

    def test_bitbucket(self):
        mine = json.loads(self.get("/bb/rest/api/1.0/dashboard/pull-requests?role=AUTHOR&state=OPEN&start=0&limit=100"))
        review = json.loads(self.get("/bb/rest/api/1.0/dashboard/pull-requests?role=REVIEWER&state=OPEN&start=0&limit=100"))
        self.assertEqual(sorted(p["id"] for p in mine["values"]), [318, 320])
        self.assertEqual([p["id"] for p in review["values"]], [95])
        p = mine["values"][0]
        self.assertEqual(p["toRef"]["repository"]["project"]["key"], "PAY")
        acts = json.loads(self.get("/bb/rest/api/1.0/projects/PAY/repos/payments-api/pull-requests/318/activities?start=0&limit=100"))
        self.assertEqual(acts["values"][0]["comment"]["author"]["name"], "maya")
        merge = json.loads(self.get("/bb/rest/api/1.0/projects/PAY/repos/payments-api/pull-requests/318/merge"))
        self.assertFalse(merge["canMerge"])
        stats = json.loads(self.get("/bb/rest/build-status/1.0/commits/stats/" + p["fromRef"]["latestCommit"]))
        self.assertTrue(stats["successful"] or stats["inProgress"])

    def test_calendar(self):
        import datetime as dt
        from mycenter.services import ical
        u = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc)
        evs = ical.events(self.get("/calendar.ics"), u(self.now - 86400), u(self.now + 2 * 86400), "you@acme.example")
        self.assertEqual({e["subject"] for e in evs}, {e["title"] for e in self.sc["calendar"]})

    def test_nothing_real(self):  # DEMO-7
        cfg = demo.sources("http://127.0.0.1:1", self.sc)
        self.assertIsNone(cfg["github"])
        urls = [cfg["bitbucket"]["url"]] + [x["url"] for x in cfg["jira"] + cfg["ical"]]
        self.assertTrue(all(x.startswith("http://127.0.0.1:1/") for x in urls), urls)
        for s in self.sc["sessions"]:
            for url in s.get("prs", []):
                self.assertTrue(url.startswith("{bitbucket}/") or "github.com/acme/" in url, url)

if __name__ == "__main__":
    unittest.main()
