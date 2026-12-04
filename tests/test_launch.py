"""launch() passes the settings' permission mode to a new session only (S-1, S-7)."""
import os, sys, tempfile, unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from mycenter.sessions import actions  # noqa: E402


class PermissionMode(unittest.TestCase):
    def run_launch(self, ns, **kw):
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


class InTheApp(unittest.TestCase):
    """S-2: in the Claude app the board cannot set a session's name, model, effort, permission mode or color: the session
    opens with its prompt waiting in the input box, and its id is not known."""

    def test_nothing_but_the_prompt(self):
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
