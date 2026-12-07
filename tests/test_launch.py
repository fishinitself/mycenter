"""launch() passes the settings' permission mode to a new session only (S-1, S-7)."""
import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mycenter.sessions import actions  # noqa: E402


class PermissionMode(unittest.TestCase):
    def run_launch(self, ns, **kw):
        actions._STARTS.clear()  # S-16 would take a repeated start in these tests for the same one
        with mock.patch.object(actions, "config", return_value={"new_session": ns}), \
             mock.patch.object(actions, "in_app", return_value=False), \
             mock.patch.object(actions, "new_tab") as tab, mock.patch.object(actions.ops, "step"):
            actions.launch(tempfile.gettempdir(), **kw)
        return tab.call_args[0][0]

    def test_new_session_gets_the_mode(self):
        self.assertIn("--permission-mode acceptEdits", self.run_launch({"permission_mode": "acceptEdits"}))

    def test_resumed_session_keeps_its_own(self):
        self.assertNotIn("--permission-mode", self.run_launch({"permission_mode": "plan"}, resume="abc"))

    def test_unset_passes_nothing(self):
        self.assertNotIn("--permission-mode", self.run_launch({}))


class OneStart(unittest.TestCase):
    """S-16: the same start asked twice within seconds starts one session; another start, or the same after the time
    or after a failed start, starts again."""

    def setUp(self):
        actions._STARTS.clear()

    def starts(self, *calls, fail_first=False):
        n = {"tabs": 0}

        def tab(line):
            n["tabs"] += 1
            if fail_first and n["tabs"] == 1:
                raise RuntimeError("no terminal")
        with mock.patch.object(actions, "config", return_value={"new_session": {}}), mock.patch.object(actions, "in_app", return_value=False), \
             mock.patch.object(actions, "new_tab", side_effect=tab), mock.patch.object(actions, "queue_commands"), mock.patch.object(actions.ops, "step"), \
             mock.patch.object(actions, "DATA", tempfile.mkdtemp()):
            sids = []
            for kw in calls:
                try:
                    sids.append(actions.launch(tempfile.gettempdir(), **kw))
                except RuntimeError:
                    sids.append("failed")
        return n["tabs"], sids

    def test_twice_is_once(self):
        tabs, sids = self.starts({"name": "x#1", "prompt": "Review PR 1"}, {"name": "x#1", "prompt": "Review PR 1"})
        self.assertEqual(tabs, 1)
        self.assertEqual(sids[0], sids[1])

    def test_at_once_from_two_requests(self):
        import threading
        out = []
        with mock.patch.object(actions, "config", return_value={"new_session": {}}), mock.patch.object(actions, "in_app", return_value=False), \
             mock.patch.object(actions, "new_tab") as tab, mock.patch.object(actions, "queue_commands"), mock.patch.object(actions.ops, "step"), \
             mock.patch.object(actions, "DATA", tempfile.mkdtemp()):
            ts = [threading.Thread(target=lambda: out.append(actions.launch(tempfile.gettempdir(), name="y", prompt="same"))) for _ in range(4)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(tab.call_count, 1)
        self.assertEqual(len(set(out)), 1)  # all four got the one session's id, none a None
        self.assertIsNotNone(out[0])

    def test_another_start_starts(self):
        tabs, _ = self.starts({"name": "x#1", "prompt": "Review PR 1"}, {"name": "x#2", "prompt": "Review PR 2"})
        self.assertEqual(tabs, 2)

    def test_after_the_time_it_starts_again(self):
        self.starts({"name": "x#1", "prompt": "p"})
        for k in list(actions._STARTS):
            actions._STARTS[k] = (actions._STARTS[k][0] - actions.START_AGAIN - 1, actions._STARTS[k][1])
        tabs, _ = self.starts({"name": "x#1", "prompt": "p"})
        self.assertEqual(tabs, 1)

    def test_a_failed_start_can_be_asked_again(self):
        tabs, sids = self.starts({"name": "z", "prompt": "p"}, {"name": "z", "prompt": "p"}, fail_first=True)
        self.assertEqual(tabs, 2)
        self.assertEqual(sids[0], "failed")


class InTheApp(unittest.TestCase):
    """S-2: in the Claude app the board cannot set a session's name, model, effort, permission mode or color: the session
    opens with its prompt waiting in the input box, and its id is not known."""

    def test_nothing_but_the_prompt(self):
        actions._STARTS.clear()
        with mock.patch.object(actions, "config", return_value={"new_session": {"model": "opus", "permission_mode": "plan"}}), \
             mock.patch.object(actions, "in_app", return_value=True), mock.patch.object(actions, "app_new") as app, \
             mock.patch.object(actions, "new_tab") as tab, mock.patch.object(actions, "queue_commands") as q, mock.patch.object(actions.ops, "step"):
            sid = actions.launch(tempfile.gettempdir(), name="ABC-1 x", prompt="do it", model="haiku", effort="low", color="blue")
        self.assertIsNone(sid)
        self.assertEqual(app.call_args[0][1], "do it")
        self.assertFalse(tab.called or q.called)  # no command line with flags, no /color typed


class Color(unittest.TestCase):
    """S-3: a new session's color is the board's: its task's earlier color, else the least used of the colors offered,
    never one of auto_colors_exclude."""

    def pick(self, used, prefer=None):
        cfg = {"colors": ["red", "blue", "green"], "auto_colors_exclude": ["red"]}
        with mock.patch.object(actions, "config", return_value=cfg):
            return actions.pick_color(used, prefer)

    def test_the_tasks_color_first(self):
        self.assertEqual(self.pick(["green"], prefer="green"), "green")
        self.assertEqual(self.pick([], prefer="red"), "red")  # excluded from the automatic pick only

    def test_the_least_used_but_never_excluded(self):
        self.assertEqual(self.pick(["blue"]), "green")
        self.assertEqual(self.pick(["blue", "green"]), "blue")
        self.assertNotEqual(self.pick(["blue", "blue", "green", "green"]), "red")


if __name__ == "__main__":
    unittest.main()
