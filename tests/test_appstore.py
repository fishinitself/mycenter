"""S-20 (#252): sessions in the Claude app: the board reads the app's own store; close takes them off the board; switch
on waits for the app to show each one."""
import json, os, shutil, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.sessions import appstore, core

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "recorded", "claude-app")
SID = "11111111-2222-3333-4444-555555555555"


class Store(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.org = os.path.join(self.root, "acct", "org")
        os.makedirs(self.org)
        with open(os.path.join(HERE, f"local_{SID}.json")) as f:
            self.rec = json.load(f)
        self.write()
        self.p = [mock.patch.object(appstore, "roots", lambda: [self.root]),
                  mock.patch.object(appstore, "OPEN_PATH", os.path.join(self.root, "app_open.json")),
                  mock.patch.dict(appstore._open, {"loaded": True, "map": {}}), mock.patch.dict(appstore._files, {}, clear=True)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        shutil.rmtree(self.root)

    def write(self, **kw):
        path = os.path.join(self.org, f"local_{SID}.json")
        with open(path, "w") as f:
            json.dump({**self.rec, **kw}, f)
        os.utime(path, (time.time() + len(kw), time.time() + len(kw)))  # a new mtime: read again

    def test_reads_the_apps_store(self):
        r = appstore.records()[SID]
        self.assertEqual((r["app_id"], r["cwd"], r["title"], r["archived"]), (f"local_{SID}", "/Users/me/work/runbooks", "Fix the release notes", False))

    def test_only_the_boards_sessions_and_while_the_app_has_them(self):
        self.assertEqual(appstore.live(), [])  # the app's other sessions are not the board's
        appstore.mark(SID)
        self.assertEqual([x[0] for x in appstore.live()], [SID])
        self.write(isArchived=True)  # archived in the app: forgotten
        self.assertEqual(appstore.live(), [])
        self.assertEqual(appstore.opened(), {})
        appstore.mark("never-came", time.time() - 300)  # a link the app never took
        appstore.live()
        self.assertEqual(appstore.opened(), {})

    def test_an_idle_app_session_is_live_on_the_board(self):
        """No process, no registry file: main's board does not see it at all."""
        reg = tempfile.mkdtemp()
        os.makedirs(os.path.join(reg, "sessions"))
        appstore.mark(SID)
        idx = mock.Mock(find_path=lambda sid: None)
        try:
            with mock.patch.object(core, "CLAUDE", reg):
                live = core.live_sessions(idx)
        finally:
            shutil.rmtree(reg)
        self.assertEqual(len(live), 1)
        s = live[0]
        self.assertEqual((s["entry"]["id"], s["host"], s["status"], s["tty"], s["app_id"], s["name"]),
                         (SID, "app", "idle", None, f"local_{SID}", "Fix the release notes"))

    def test_a_turn_in_the_app_makes_it_the_boards(self):
        reg = tempfile.mkdtemp()
        os.makedirs(os.path.join(reg, "sessions"))
        with open(os.path.join(reg, "sessions", "4242.json"), "w") as f:
            json.dump({"pid": 4242, "sessionId": SID, "kind": "interactive", "entrypoint": "claude-desktop", "status": "busy",
                       "hostSessionId": f"local_{SID}", "cwd": "/w"}, f)
        idx = mock.Mock(find_path=lambda sid: None)
        try:
            with mock.patch.object(core, "CLAUDE", reg), mock.patch.object(core, "alive", lambda pid: True), \
                    mock.patch.object(core, "_proc", lambda pid: (None, 1)):
                live = core.live_sessions(idx)
        finally:
            shutil.rmtree(reg)
        self.assertEqual([(s["host"], s["status"]) for s in live], [("app", "busy")])  # once, from the registry
        self.assertIn(SID, appstore.opened())  # and kept after the turn

    def test_wait_open(self):
        sent = time.time()
        self.assertFalse(appstore.wait_open(SID, sent, timeout=0.3, step=0.1))  # focused before the link: not this one
        self.write(lastFocusedAt=int((sent + 1) * 1000))
        self.assertTrue(appstore.wait_open(SID, sent, timeout=0.3, step=0.1))

    def test_close_all_and_switch_on(self):
        """S-19, S-20: Close all takes an app session off the board at once; Switch on waits for the app to show it."""
        from mycenter.board import power, sessionops
        app = {"entry": {"id": SID}, "tty": None, "host": "app", "status": "idle", "pid": None}
        appstore.mark(SID)
        st = {}
        with mock.patch.object(power.core, "live_sessions", return_value=[app]), \
                mock.patch.multiple(power.actions, load_state=lambda: json.loads(json.dumps(st)), update_state=lambda fn: fn(st),
                                    front=lambda: {}, pending=lambda: {}):
            self.assertEqual(power.power_off(), 1)  # main: "nothing to close"
            self.assertEqual(st["power_off"]["closing"], [])  # nothing waits for it
            self.assertEqual(appstore.opened(), {})  # off the board; the app keeps it
            with mock.patch.object(sessionops, "resume_session"), mock.patch.object(power.actions, "in_app", lambda: True), \
                    mock.patch.object(appstore, "wait_open", lambda sid, since, **k: False):
                st["power_on"] = {"items": [{"sid": SID, "state": "waiting"}]}
                power._open_all([SID], pause=0)
            self.assertEqual(st["power_on"]["items"][0]["state"], "failed")
            self.assertEqual(st["power_on"]["items"][0]["why"], "app")


if __name__ == "__main__":
    unittest.main()
