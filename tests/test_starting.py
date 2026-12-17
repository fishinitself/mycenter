"""S-21 (#245): a session the board started that has not come up: what its tab waits for."""
import os, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.sessions import actions, starting

TRUST = """ Do you trust the files in this folder?

 /Users/me/work/new-repo

 Claude Code may read, write, or execute files contained in this directory.
 ❯ 1. Yes, proceed
   2. No, exit
"""


class Starting(unittest.TestCase):
    def setUp(self):
        starting._screens.clear()
        for n in os.listdir(starting.DIR) if os.path.isdir(starting.DIR) else []:
            os.remove(os.path.join(starting.DIR, n))

    def put(self, sid, tty, age):
        starting.prefix(sid)
        p = starting.path(sid)
        with open(p, "w") as f:
            f.write(tty + "\n")
        os.utime(p, (time.time() - age, time.time() - age))

    def test_kinds(self):
        self.assertEqual(starting.kind_of(TRUST), "trust")
        self.assertEqual(starting.kind_of("Select login method:\n 1. Claude account"), "login")
        self.assertEqual(starting.kind_of("zsh: command not found: claude"), "missing")
        self.assertEqual(starting.kind_of("Settings Error\n ~/.claude/settings.json: invalid"), "settings")
        self.assertEqual(starting.kind_of("✻ Welcome to Claude Code"), "starting")

    def test_the_trust_question_is_named(self):
        drv = mock.Mock(screen=mock.Mock(return_value=TRUST))
        self.put("s-new", "/dev/ttys042", 2)
        with mock.patch.object(starting.terminals, "of_tty", return_value=drv):
            self.assertEqual(starting.waiting(set()), {})  # a start that may go well is not looked at
            self.put("s-new", "/dev/ttys042", 8)
            w = starting.waiting(set())
            self.assertEqual((w["s-new"]["why"], w["s-new"]["tty"]), ("trust", "/dev/ttys042"))
            starting.waiting(set())
            self.assertEqual(drv.screen.call_count, 1)  # kept a few seconds
            self.assertEqual(starting.waiting({"s-new"}), {})  # it came up: forgotten
            self.assertFalse(os.path.exists(starting.path("s-new")))

    @unittest.skipIf(os.name == "nt", "a POSIX shell's launch line")
    def test_launch_writes_the_tty_first(self):
        lines = []
        with mock.patch.object(actions, "new_tab", lines.append), mock.patch.object(actions, "in_app", lambda: False):
            actions._launch(TMP, None, None, None, False, "abc-1", None, None, None)
        self.assertTrue(lines[0].startswith("tty > " + starting.path("abc-1")), lines[0])

    def test_state_has_it(self):
        from mycenter.board import views
        self.put("s-new", "/dev/ttys042", 8)
        drv = mock.Mock(screen=mock.Mock(return_value=TRUST))
        with mock.patch.object(starting.terminals, "of_tty", return_value=drv), \
                mock.patch.object(views.core, "live_sessions", return_value=[]):
            d = views.state()
        self.assertEqual(d["starting"]["s-new"]["why"], "trust")


if __name__ == "__main__":
    unittest.main()
