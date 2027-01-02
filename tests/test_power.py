"""#97: the power switch: switched on again, each session's outcome is kept for the page (opened, or failed and why)."""
import unittest
from unittest import mock

from home import TMP  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.board import base, power, repos, sessionops
from mycenter.sessions import actions, core


class PowerOn(unittest.TestCase):
    def test_outcomes(self):
        e = lambda sid, title: core.Entry(id=sid, path="/x/" + sid + ".jsonl", title=title, cwd="/w/" + sid)
        entries = {"a": e("a", "Alpha"), "b": e("b", "Beta"), "c": e("c", "Gamma")}
        actions.update_state(lambda st: st.__setitem__("power_off", {"ts": 1, "sessions": ["a", "b", "c"], "closing": []}))

        def resume(sid, keep_model=False):
            if sid == "c":
                raise RuntimeError("iTerm2 did not answer")
        with mock.patch.dict(base.INDEX.entries, entries, clear=True), mock.patch.object(core, "live_sessions", return_value=[]), \
                mock.patch.object(power.threading, "Thread") as th, mock.patch.object(sessionops, "resume_session", side_effect=resume), \
                mock.patch.object(repos, "gone_dir", side_effect=lambda sid: {"path": "/w/b"} if sid == "b" else None):
            self.assertEqual(power.power_on(), 3)
            st = actions.load_state()
            self.assertNotIn("power_off", st)
            self.assertEqual([(x["name"], x["state"]) for x in st["power_on"]["items"]], [("Alpha", "waiting"), ("Beta", "waiting"), ("Gamma", "waiting")])
            power._open_all(th.call_args.kwargs["args"][0], pause=0)
        got = {x["sid"]: (x["state"], x.get("why")) for x in actions.load_state()["power_on"]["items"]}
        self.assertEqual(got, {"a": ("opened", ""), "b": ("failed", "gone"), "c": ("failed", "iTerm2 did not answer")})
        power.power_on_seen({})
        self.assertNotIn("power_on", actions.load_state())


    def test_one_not_read_yet_is_said(self):
        """ARCH-22 (#820): a session of the power-off the board has not read yet is not left out in silence: it is in
        the outcomes, failed, with why, for its Retry."""
        e = core.Entry(id="a", path="/x/a.jsonl", title="Alpha", cwd="/w/a")
        actions.update_state(lambda st: st.__setitem__("power_off", {"ts": 1, "sessions": ["a", "new1"], "closing": []}))
        with mock.patch.dict(base.INDEX.entries, {"a": e}, clear=True), mock.patch.object(core, "live_sessions", return_value=[]), \
                mock.patch.object(power.threading, "Thread"):
            power.power_on()
        got = {x["sid"]: (x["state"], x.get("why")) for x in actions.load_state()["power_on"]["items"]}
        self.assertEqual(got, {"a": ("waiting", None), "new1": ("failed", "unknown")})
        power.power_on_seen({})


if __name__ == "__main__":
    unittest.main()
