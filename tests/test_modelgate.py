"""SEC-15: a failed call to the model is not repeated at once; the board's own calls wait while the model can't answer."""
import datetime, subprocess, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import checks, recaps
from mycenter.services import modelgate

LIMIT = "Claude AI usage limit reached|1700003600"


class Gate(unittest.TestCase):
    """SEC-15: what a failure says, and how long the board's own calls wait."""

    def setUp(self):
        modelgate.ok()

    def tearDown(self):
        modelgate.ok()

    def test_kinds(self):
        self.assertEqual(modelgate.kind_of(RuntimeError(LIMIT)), "limit")
        self.assertEqual(modelgate.kind_of(RuntimeError("You've hit your limit · resets 3pm (Europe/Berlin)")), "limit")
        self.assertEqual(modelgate.kind_of(RuntimeError("Invalid API key · Please run /login")), "login")
        self.assertEqual(modelgate.kind_of(FileNotFoundError("claude")), "missing")
        self.assertEqual(modelgate.kind_of(subprocess.TimeoutExpired("claude", 180)), "error")
        self.assertEqual(modelgate.kind_of(ValueError("Expecting value")), "error")

    def test_reset_time(self):
        now = datetime.datetime(2026, 12, 17, 10, 0).timestamp()
        self.assertEqual(modelgate.reset_at(LIMIT, now), 1700003600)
        self.assertEqual(datetime.datetime.fromtimestamp(modelgate.reset_at("limit · resets 3pm", now)).hour, 15)
        at = datetime.datetime.fromtimestamp(modelgate.reset_at("resets at 9:30", now))  # gone today: tomorrow's
        self.assertEqual((at.day, at.hour, at.minute), (18, 9, 30))
        self.assertIsNone(modelgate.reset_at("limit reached", now))

    def test_waits(self):
        now = 1_000_000.0
        modelgate.failed(RuntimeError("limit reached · resets 3pm"), now)
        self.assertFalse(modelgate.open_(now + 60))
        st = modelgate.status(now)
        self.assertEqual(st["kind"], "limit")
        self.assertEqual(st["until"], int(modelgate.reset_at("resets 3pm", now) + 60))
        modelgate.ok()
        modelgate.failed(RuntimeError("usage limit reached"), now)  # no time named: 30 minutes
        self.assertEqual(modelgate.status(now)["until"], int(now + modelgate.LIMIT_WAIT))
        modelgate.ok()
        modelgate.failed(RuntimeError("Please run /login"), now)
        self.assertEqual(modelgate.status(now)["kind"], "login")
        modelgate.ok()
        pauses = []
        for _ in range(7):  # another error: a pause that grows, up to 30 minutes
            modelgate.failed(RuntimeError("unreachable (network or VPN?)"), now)
            pauses.append(modelgate._st("claude")["until"] - now)
        self.assertEqual(pauses, [60, 120, 300, 600, 1800, 1800, 1800])
        self.assertIsNone(modelgate.status(now))  # a passing error: no bar
        self.assertFalse(modelgate.open_(now))
        modelgate.retry()  # the bar's Retry
        self.assertTrue(modelgate.open_(now))

    def test_a_click_is_not_held_and_its_answer_opens(self):
        modelgate.failed(RuntimeError(LIMIT))
        self.assertFalse(modelgate.open_())
        self.assertEqual(modelgate.call(lambda x: x, "fine"), "fine")  # the user's click goes; it answered
        self.assertTrue(modelgate.open_())
        self.assertIsNone(modelgate.status())


class Callers(unittest.TestCase):
    """SEC-15: the recaps and the Radar's check ask once, then wait; Retry lets them ask again."""

    def setUp(self):
        modelgate.ok()
        self.saved = (dict(recaps._cache), list(recaps._feed), dict(recaps._pending))
        recaps._cache.clear(); recaps._feed.clear(); recaps._pending.clear()
        recaps._state["loaded"] = True

    def tearDown(self):
        modelgate.ok()
        for x, v in zip((recaps._cache, recaps._feed, recaps._pending), self.saved):
            x.clear(); x.update(v) if isinstance(x, dict) else x.extend(v)

    def test_recaps_ask_once_while_the_limit_holds(self):
        """#240: with the quota gone, five refreshes of an unchanged session made five calls."""
        calls = []
        def ask(*a, **k):
            calls.append(1)
            raise RuntimeError(LIMIT)
        s = {"entry": {"id": "a", "last_text_ts": "t1", "last_prompt": "go", "first_prompt": "fix it"}, "name": "A"}
        index = mock.Mock(find_path=lambda sid: "/x.jsonl")
        with mock.patch.object(recaps, "tail", lambda p: "User: go"), mock.patch.object(recaps, "_save", lambda: None), \
                mock.patch.object(recaps.config, "get", lambda: {"radar": {}}):
            for _ in range(5):
                recaps.note([(s, False)], index)
                while recaps.run_once(ask):
                    pass
            self.assertEqual(len(calls), 1)
            self.assertEqual(modelgate.status()["kind"], "limit")
            self.assertEqual(recaps._pending, {})  # nothing piles up for later
            with mock.patch.object(checks, "_wake"):
                checks.retry()  # the bar's Retry
            recaps.note([(s, False)], index)
            recaps.run_once(ask)
            self.assertEqual(len(calls), 2)

    def test_the_check_waits_and_keeps_its_candidates(self):
        calls = []
        def ask(*a, **k):
            calls.append(1)
            raise RuntimeError("Please run /login")
        with mock.patch.dict(checks._pending, {"m:1|": {"kind": "mail", "text": "hi"}}, clear=True), \
                mock.patch.dict(checks._cache, {}, clear=True), \
                mock.patch.dict(checks._state, {"consent": "yes", "loaded": True}), \
                mock.patch.object(checks.config, "get", lambda: {"radar": {}}):
            for _ in range(3):
                self.assertEqual(checks.run_once(ask), 0)
            self.assertEqual(len(calls), 1)
            self.assertIn("m:1|", checks._pending)  # checked when the model answers again
            self.assertEqual(modelgate.status()["kind"], "login")


if __name__ == "__main__":
    unittest.main()


class NoProjectSettings(unittest.TestCase):
    """SEC-16 (#246): every background call to the model runs without the user's or the project's settings."""

    def test_the_handoff_fork_has_no_settings(self):
        from mycenter.services import connections
        from mycenter.sessions import handoff
        seen = []
        def run(cmd, **kw):
            seen.append(cmd)
            return mock.Mock(returncode=0, stdout='{"result": "handoff"}', stderr="")
        handoff._jobs[("s1", "PAY-1")] = {}
        with mock.patch.object(connections.subprocess, "run", run):
            handoff._run("s1", "PAY-1", TMP, "en")
        cmd = seen[0]
        self.assertIn("--fork-session", cmd)
        i = cmd.index("--setting-sources")  # main: ValueError
        self.assertEqual(cmd[i + 1], "")

    def test_no_call_loads_them(self):
        import os, re
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mycenter")
        for d, _, fs in os.walk(root):
            for f in fs:
                if f.endswith(".py"):
                    with open(os.path.join(d, f), encoding="utf-8") as fh:
                        self.assertNotRegex(fh.read(), re.compile(r"own_settings\s*=\s*True"), f)
