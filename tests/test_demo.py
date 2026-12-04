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


if __name__ == "__main__":
    unittest.main()
