"""CX-22 (#301): the board against a real `codex` (its app-server as a child of the test), on a Codex home made here
and thrown away: never the user's ~/.codex, their threads or their daemon. Runs where codex is installed; CI has
none and skips it (MYCENTER_CODEX_CONTRACT=0 skips it anywhere)."""
import copy, json, os, shutil, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.services import connections
from mycenter.services.kinds import codex as kcodex
from mycenter.sessions import codexlog
from mycenter.settings import config

EXE = shutil.which("codex")
TID = "0199aaaa-bbbb-7ccc-8ddd-eeeeeeeeeeee"


@unittest.skipUnless(EXE and os.environ.get("MYCENTER_CODEX_CONTRACT", "1") != "0" and not os.environ.get("CI"),
                     "no codex here (CI): the contract with a real Codex runs where it is installed")
class RealCodex(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(dir=TMP)  # the Codex home of this test only
        env = {k: v for k, v in os.environ.items() if not k.startswith("CODEX_")}
        env["CODEX_HOME"] = self.home
        env["MYCENTER_CODEX_CLI"] = EXE  # #838: this test alone runs the real codex (home.py keeps it from the others)
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.server = kcodex.CodexServer()
        self.assertTrue(self.server.home().startswith(TMP))
        self.assertIsNone(self.server._sock())  # no daemon in a home made here: the board's own child answers

    def tearDown(self):
        self.server.close()
        self.env.stop()
        shutil.rmtree(self.home, ignore_errors=True)

    def plant(self, recs):
        """A thread as Codex keeps it: a rollout file under sessions/<date>/."""
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        d = os.path.join(self.home, "sessions", "2026", "12", "18")
        os.makedirs(d)
        p = os.path.join(d, "rollout-2026-12-18T10-00-00-%s.jsonl" % TID)
        meta = {"id": TID, "timestamp": now, "cwd": "/w/repo", "originator": "Codex Desktop", "cli_version": "0.0.0",
                "source": "vscode", "model_provider": "openai"}
        with open(p, "w", encoding="utf-8") as f:
            for typ, pl in [("session_meta", meta)] + recs:
                f.write(json.dumps({"timestamp": now, "type": typ, "payload": pl}) + "\n")
        return p

    def turn(self):
        return [("event_msg", {"type": "task_started", "turn_id": "t1"}),
                ("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "fix the flaky test"}]}),
                ("event_msg", {"type": "user_message", "message": "fix the flaky test", "kind": "plain"})]

    def test_its_threads_as_the_board_reads_them(self):
        """thread/list gives every field the board reads (CX-2, CX-3, CX-21), and the planted thread with its path."""
        p = self.plant(self.turn())
        got = self.server.threads(time.time() - 3600)
        self.assertEqual([t["id"] for t in got], [TID])
        t = got[0]
        for k in ("id", "path", "cwd", "originator", "status", "updatedAt", "createdAt", "name", "gitInfo", "parentThreadId", "agentRole"):
            self.assertIn(k, t)
        self.assertEqual((os.path.realpath(t["path"]), t["cwd"], t["originator"], t["status"]["type"]),
                         (os.path.realpath(p), "/w/repo", "Codex Desktop", "notLoaded"))
        self.assertIsInstance(t["updatedAt"], int)

    def test_a_card_and_its_name(self):
        """The card the board makes of a real Codex's answer; renaming it (CX-21) goes to Codex's own store."""
        self.plant(self.turn())
        c = copy.deepcopy(config.DEFAULTS)
        c["codex"] = {"on": True, "live_hours": 8}
        agents.codex._cache = (0.0, [], [], False)
        codexlog.LOG.entries.clear()
        codexlog.LOG.state.clear()
        with mock.patch.object(config, "get", return_value=c), mock.patch.object(connections, "codex", self.server), \
                mock.patch.object(codexlog, "cli_ttys", return_value=[]):
            got = agents.codex.live_sessions(None)
            self.assertEqual([(s["entry"]["id"], s["host"], s["status"], s["name"]) for s in got], [(TID, "app", "busy", "fix the flaky test")])
            self.assertEqual(agents.codex.change(TID, name="Flaky test"), [])
            agents.codex._cache = (0.0, [], [], False)
            self.assertEqual([s["name"] for s in agents.codex.live_sessions(None)], ["Flaky test"])

    def test_the_hooks_answer(self):
        """hooks/list, which CX-12 reads for the config guard's trust: the shape the board takes apart."""
        got = self.server.call("hooks/list", {"cwds": [self.home]})
        self.assertIsInstance(got.get("data"), list)
        self.assertEqual(got["data"][0].get("cwd"), self.home)
        self.assertIsInstance(got["data"][0].get("hooks"), list)


if __name__ == "__main__":
    unittest.main()
