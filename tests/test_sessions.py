"""mycenter/sessions: lanes, the command queue, terminals, the handoff, a removed worktree.
Run: python3 -m unittest discover -s tests"""
import contextlib
import copy, json, os, shutil, subprocess, sys, tempfile, time, unittest
from unittest import mock

from home import TMP  # first: the test home, before mycenter reads it
from mycenter.sessions import actions, core, terminals
from mycenter.settings import i18n


class Classify(unittest.TestCase):
    """Which lane a session goes to, from the registry status and the transcript."""

    def lane(self, status=None, waiting_for=None, **entry):
        return core.classify({"status": status, "waiting_for": waiting_for, "entry": entry})

    def test_busy(self):
        self.assertEqual(self.lane("busy")[0], "busy")

    def test_waits_for_permission(self):
        self.assertEqual(self.lane("waiting", "permission prompt"), ("me", {"code": "permission", "arg": None}))

    def test_waits_for_answer(self):
        self.assertEqual(self.lane("waiting", "input needed"), ("me", {"code": "question"}))

    def test_question_in_last_text(self):
        self.assertEqual(self.lane("idle", last_text="Shall I push it?**"), ("me", {"code": "question"}))

    def test_done(self):
        self.assertEqual(self.lane("idle", last_text="Done."), ("done", {"code": "ready"}))

    def test_unanswered_turn(self):
        """TURN-14 (#459): an instructed turn whose answer a tool call or an interruption followed asks nothing, its text
        before is not read; a reader that came in mid-turn does not know the turn, so TURN-6 reads the text."""
        from mycenter.sessions import marks
        st = marks.state(); marks.instructed(st, marks.TOKEN); marks.answer(st, "👉 Which region?", 100.0); marks.drop(st)
        self.assertTrue(core.unanswered(st))
        self.assertEqual(core.classify({"entry": {"last_text": "👉 Which region?", "unanswered": core.unanswered(st)}, "status": "idle"}), ("done", {"code": "ready"}))
        marks.came_in_mid_turn(st)
        self.assertFalse(core.unanswered(st))
        self.assertFalse(core.unanswered(marks.state()))  # never instructed: TURN-6
        st = marks.state(); marks.instructed(st, marks.TOKEN); marks.answer(st, "Which region?", 100.0)
        self.assertFalse(core.unanswered(st))  # an unmarked answer: TURN-6 reads it

    def test_one_question_rule(self):  # TURN-6 (#457): the review's cases of #397, now the server's one rule
        cases = [("Исправлено; тесты прошли.", False), ("Opened /items?id=2.", False), ("Продолжить? Выберите вариант.", True),
                 ("続行しますか？", True), ("Να το δημοσιεύσω;", True), ("Done:\n    y = g(x);", False), ("**Publish it?**", True),
                 ("Done. Whom should I ask?", True), ("See https://x.org/a?b=1", False), ("هل أتابع؟", True),
                 ("Shall I?\n\nDone.", False), ('{"note": "Retry? Ask again."}', False), ("", False), (None, False)]
        self.assertEqual([c for c in cases if core.asks(c[0]) != c[1]], [])

    def test_the_mark_decides(self):  # TURN-18 (#395 step 4): the session's own mark, not the text's end
        ask = {"mark": "👉", "words": "Run the login and say done", "since": "2026-12-23T12:29:06Z"}
        self.assertEqual(self.lane("idle", last_text="Run gh auth login.\n\n👉 Run the login and say done", turn_mark=ask),
                         ("me", {"code": "question", "arg": "Run the login and say done"}))
        for m in ("✅", "💡"):
            self.assertEqual(self.lane("idle", last_text=m + " Want CI too?", turn_mark={"mark": m, "words": "Want CI too?"}), ("done", {"code": "ready"}))
        # M-0c (#601): 👥 waits on others, in the mark's words
        self.assertEqual(self.lane("idle", last_text="👥 Waiting for Ann's review.", turn_mark={"mark": "👥", "words": "Waiting for Ann's review."}),
                         ("others", {"code": "waits_for", "arg": "Waiting for Ann's review."}))
        # M-0b (#581): ⏳ is idle too, and says what it waits for in its own words
        self.assertEqual(self.lane("idle", last_text="⏳ Waiting for CI.", turn_mark={"mark": "⏳", "words": "Waiting for CI."}),
                         ("wait", {"code": "waits_on", "arg": "Waiting for CI."}))
        self.assertEqual(self.lane("idle", last_text="Shall I push it?", turn_mark=None), ("me", {"code": "question"}))  # no mark: TURN-6
        self.assertEqual(self.lane("waiting", "permission prompt", turn_mark={"mark": "✅", "words": "Done"})[1]["code"], "permission")  # runtime first


class WaitsOn(unittest.TestCase):
    """M-0b (#581): an idle session whose own work goes on (a background task it started, a wake-up it scheduled)
    says so, and what it waits for, in the words it gave; read from its transcript."""

    def feed(self, *recs):
        e = core.Entry(id="s1", path="/x.jsonl")
        for r in recs:
            e.feed(r, core.key_re())
        return e

    @staticmethod
    def iso(sec):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(sec))

    def bg(self, call, desc, tid, at, cmd="gh pr checks 7 --watch"):
        return [{"type": "assistant", "timestamp": self.iso(at), "message": {"content": [
                    {"type": "tool_use", "id": call, "name": "Bash", "input": {"command": cmd, "description": desc, "run_in_background": True}}]}},
                {"type": "user", "timestamp": self.iso(at + 1), "toolUseResult": {"stdout": "", "backgroundTaskId": tid},
                 "message": {"content": [{"type": "tool_result", "tool_use_id": call, "content": "Command running in background with ID: " + tid}]}}]

    @staticmethod
    def note(tid, status="completed"):
        return f"<task-notification>\n<task-id>{tid}</task-id>\n<status>{status}</status>\n</task-notification>"

    def test_a_background_task_until_it_ends(self):
        now = time.time()
        e = self.feed(*self.bg("c1", "Watch CI and merge PR 7", "b1", now - 120), *self.bg("c2", "Run the smoke", "b2", now - 60, "node t.mjs"))
        self.assertEqual([w["id"] for w in e.bg_waits], ["b2", "b1"])  # newest first
        s = {"status": "shell", "entry": e.to_dict(), "bg": [{"age": 60, "cmd": "node t.mjs"}]}
        self.assertEqual(core.classify(s), ("wait", {"code": "waits_on", "arg": "Run the smoke"}))
        e.feed({"type": "queue-operation", "operation": "enqueue", "content": self.note("b2")}, core.key_re())  # it ended
        self.assertEqual(core.classify({**s, "entry": e.to_dict()}), ("wait", {"code": "waits_on", "arg": "Watch CI and merge PR 7"}))
        e.feed({"type": "attachment", "attachment": {"type": "queued_command", "prompt": self.note("b1", "failed")}}, core.key_re())
        self.assertEqual(e.bg_waits, [])
        # a progress note does not end it; a tool's output that quotes a notification is not one
        e = self.feed(*self.bg("c3", "Watch CI", "b3", now - 30))
        e.feed({"type": "queue-operation", "operation": "enqueue", "content": self.note("b3", "running")}, core.key_re())
        e.feed({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "zz", "content": self.note("b3")}]}}, core.key_re())
        self.assertEqual([w["id"] for w in e.bg_waits], ["b3"])
        e.feed({"type": "user", "message": {"content": self.note("b3")}}, core.key_re())  # it came as the next prompt
        self.assertEqual(e.bg_waits, [])

    def test_only_while_its_shells_run_and_not_a_forgotten_one(self):
        now = time.time()
        e = self.feed(*self.bg("c1", "Watch CI", "b1", now - 60))
        self.assertEqual(core.classify({"status": "idle", "entry": e.to_dict()}), ("done", {"code": "ready"}))  # Claude Code: none runs
        old = self.feed(*self.bg("c1", "Watch CI", "b1", now - 4 * 3600))
        self.assertEqual(core.classify({"status": "shell", "entry": old.to_dict(), "bg": [{"age": 4 * 3600, "cmd": "x"}]}), ("done", {"code": "ready"}))
        # its shells run, the transcript names none of them (an index made before): the command says what
        self.assertEqual(core.classify({"status": "shell", "entry": {}, "bg": [{"age": 9000, "cmd": "old"}, {"age": 30, "cmd": "gh run watch 5"}]}),
                         ("wait", {"code": "waits_on", "arg": "gh run watch 5"}))

    def test_a_wake_up_until_it_comes(self):
        now = time.time()
        res = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "w1", "content": "Next wakeup scheduled"}]}}
        wake = lambda inp, at: {"type": "assistant", "timestamp": self.iso(at), "message": {"content": [
            {"type": "tool_use", "id": "w1", "name": "ScheduleWakeup", "input": inp}]}}
        e = self.feed(wake({"delaySeconds": 1200, "reason": "watching CI run", "prompt": "go on"}, now - 60), res)
        self.assertEqual(core.classify({"status": "idle", "entry": e.to_dict()}), ("wait", {"code": "waits_on", "arg": "watching CI run"}))
        e = self.feed(wake({"delaySeconds": 120, "reason": "r"}, now - 600), res)  # its time came
        self.assertEqual(core.classify({"status": "idle", "entry": e.to_dict()}), ("done", {"code": "ready"}))
        e = self.feed(wake({"delaySeconds": 1200, "reason": "r"}, now - 60), wake({"stop": True}, now - 30))
        self.assertIsNone(e.wake)
        e = self.feed(wake({"delaySeconds": 1200, "reason": "r"}, now - 60), {"type": "user", "timestamp": self.iso(now - 10), "message": {"content": "go on"}})
        self.assertIsNone(e.wake)  # at work again

    def test_the_mark_comes_before_a_background_task(self):  # #656 (M-0b, M-0c): the task is how it waits, the mark what for
        now = time.time()
        e = self.feed(*self.bg("c1", "Watch CI", "b1", now - 60)).to_dict()
        s = {"status": "shell", "bg": [{"age": 60, "cmd": "x"}]}
        self.assertEqual(core.classify({**s, "entry": {**e, "turn_mark": {"mark": "👉", "words": "Merge it?"}}})[0], "me")
        self.assertEqual(core.classify({**s, "entry": {**e, "turn_mark": {"mark": "💡", "words": "Shall I?"}}}), ("done", {"code": "ready"}))
        self.assertEqual(core.classify({**s, "entry": {**e, "turn_mark": {"mark": "✅", "words": "Done"}}}), ("done", {"code": "ready"}))  # a server left running
        self.assertEqual(core.classify({**s, "entry": {**e, "turn_mark": {"mark": "⏳", "words": "Waiting for CI."}}}),
                         ("wait", {"code": "waits_on", "arg": "Waiting for CI."}))  # the mark's words
        self.assertEqual(core.classify({**s, "entry": {**e, "turn_mark": {"mark": "👥", "words": "Waiting for Ann's review."}}}),
                         ("others", {"code": "waits_for", "arg": "Waiting for Ann's review."}))  # a review polled in the background
        self.assertEqual(core.classify({**s, "entry": e}), ("wait", {"code": "waits_on", "arg": "Watch CI"}))  # no mark: the task
        self.assertEqual(core.classify({**s, "status": "busy", "entry": e})[0], "busy")


class Queue(unittest.TestCase):
    def setUp(self):
        actions.update_state(lambda st: st.pop("pending", None))

    def test_same_command_replaces_older(self):  # W-4: a busy session gets it when idle, once
        actions.queue_commands("s1", ["/model a", "hello"])
        actions.queue_commands("s1", ["/model b", "hello"])
        self.assertEqual(actions.pending("s1"), ["hello", "/model b"])


class Stranded(unittest.TestCase):
    """S-15: tasks queued for a session that went away are taken off its queue, never typed into it on their own."""
    def setUp(self):
        actions.update_state(lambda st: (st.pop("pending", None), st.pop("stranded", None)))
        actions._gone.clear()

    def test_not_while_its_agents_list_is_not_whole(self):
        """#857, AG-10: missing from a list that is not whole (Codex cut it at its budget, or did not answer): not known
        gone, nothing moves; its time starts again once the list is whole."""
        actions.queue_commands("s1", ["fix the login"])
        from mycenter.board import watch
        with mock.patch.object(watch.agents, "live_sessions", return_value=[]), \
             mock.patch.object(watch.agents, "blind", return_value=frozenset({"codex"})), \
             mock.patch.object(watch.sessionops, "watch_gone") as gone, mock.patch.object(watch.power, "power_tick"), \
             mock.patch.object(watch.actions, "run_pending"), mock.patch.object(watch.actions, "sync_tab_colors"), \
             mock.patch.object(watch, "watch_pr_links"), mock.patch.object(watch, "watch_done"), \
             mock.patch.object(watch, "watch_assignments"), mock.patch("time.time", return_value=10 ** 6):
            watch.apply_once()  # the board's round: a session no agent is known for, Codex's list not whole
        self.assertEqual(actions._gone, {}, "not known gone: its time does not start")
        self.assertTrue(gone.call_args.kwargs["unknown"]("s1"), "the close notes wait the same")
        blind = lambda sid, s=None: True
        self.assertEqual(actions.strand_gone({}, now=100, unknown=blind), {})
        self.assertEqual(actions.strand_gone({}, now=200, unknown=blind), {})
        self.assertEqual(actions.strand_gone({}, now=210), {})
        self.assertEqual(actions.strand_gone({}, now=246), {"s1": ["fix the login"]})

    def test_moved_aside_after_a_while(self):
        actions.queue_commands("s1", ["/rename x", "fix the login"])
        self.assertEqual(actions.strand_gone({}, now=100), {})  # just gone: a resume is not a gap
        self.assertEqual(actions.strand_gone({"s1": {}}, now=110), {})  # back: nothing moves
        self.assertEqual(actions.strand_gone({}, now=120), {})
        self.assertEqual(actions.strand_gone({}, now=136), {"s1": ["fix the login"]})
        self.assertEqual(actions.pending("s1"), ["/rename x"])  # the slash command stays for its return
        self.assertEqual([x["text"] for x in actions.stranded("s1")], ["fix the login"])
        actions.unstrand("s1", actions.stranded("s1")[0]["id"])  # ASG-16: by its id
        self.assertEqual(actions.stranded("s1"), [])


class Terminals(unittest.TestCase):
    def test_unknown_tty_gets_default_driver(self):
        self.assertIs(terminals.of_tty("/dev/ttys999"), terminals.DEFAULT)


class OwnRuns(unittest.TestCase):
    """S-14: a session whose parent is the board (its own headless claude) is not on the board."""
    def test_left_out(self):
        reg = tempfile.mkdtemp()
        os.makedirs(os.path.join(reg, "sessions"))
        for pid, sid in ((101, "mine"), (102, "boards")):
            with open(os.path.join(reg, "sessions", f"{pid}.json"), "w") as f:
                json.dump({"pid": pid, "sessionId": sid, "kind": "interactive", "cwd": "/w"}, f)
        idx = mock.Mock(find_path=lambda sid: None)
        with mock.patch.object(core, "CLAUDE", reg), mock.patch.object(core, "alive", lambda pid: True), \
                mock.patch.object(core, "_proc", lambda pid: ("/dev/ttys1", 1 if pid == 101 else os.getpid())):
            got = [s["entry"]["id"] for s in core.live_sessions(idx)]
        shutil.rmtree(reg)
        self.assertEqual(got, ["mine"])


@unittest.skipIf(sys.platform == "win32", "the long-lived focus script is iTerm2's, on macOS; Windows cannot select() on a pipe")
class FastFocus(unittest.TestCase):
    """MCP-4: going to an iTerm2 tab asks one long-lived process (fast); when it fails or hangs, the slow way."""
    ECHO = "import sys\nfor l in sys.stdin: print('ok' if l.strip() == '/dev/a' else 'notfound', flush=True)"

    def test_answers(self):
        w = terminals.FocusWorker([sys.executable, "-c", self.ECHO])
        self.assertEqual([w.ask("/dev/a"), w.ask("/dev/b"), w.ask("/dev/a")], ["ok", "notfound", "ok"])
        pid = w.p.pid
        w.ask("/dev/a")
        self.assertEqual(w.p.pid, pid)  # the same process each time
        w.p.kill()

    def test_trouble_is_none(self):
        self.assertIsNone(terminals.FocusWorker([sys.executable, "-c", "print('boom', flush=True)"]).ask("/dev/a"))
        self.assertIsNone(terminals.FocusWorker([sys.executable, "-c", "import time; time.sleep(9)"]).ask("/dev/a", timeout=0.3))

    def test_slow_way(self):
        it = terminals.DRIVERS["iterm"]
        with mock.patch.object(it, "worker", mock.Mock(ask=lambda tty: None)), mock.patch.object(terminals, "osa", lambda sc: "ok"):
            self.assertEqual(it.focus("/dev/a"), "ok")


class ITermDriver(unittest.TestCase):
    def test_a_long_text_is_submitted_by_an_enter_of_its_own(self):
        """S-10, MCP-10 (#714): iTerm2 gets the text with no newline, then, a moment later, an Enter of its own: Claude
        Code takes fast input as a paste, and a newline inside a paste stays in the text, unsent."""
        sent = []
        with mock.patch.object(terminals, "osa", side_effect=lambda sc: sent.append(sc) or "ok"), mock.patch.object(terminals.time, "sleep"):
            self.assertEqual(terminals.ITerm().type_line("/dev/ttys3", "line one\nline two " * 20), "ok")
        self.assertEqual(len(sent), 2)
        self.assertIn("newline no", sent[0])
        self.assertIn('write text ""', sent[1])


@unittest.skipUnless(terminals.Tmux()._bin(), "tmux is not installed")
class TmuxDriver(unittest.TestCase):
    """The tmux driver against a real tmux server of its own (TMUX_TMPDIR), never the user's."""

    @classmethod
    def setUpClass(cls):
        cls.old_tmpdir = os.environ.get("TMUX_TMPDIR")
        os.environ["TMUX_TMPDIR"] = tempfile.mkdtemp(prefix="mc-tmux-")
        os.environ.pop("TMUX", None)
        cls.drv = terminals.DRIVERS["tmux"]
        cls.hosts = {k: terminals.DRIVERS[k].new_tab for k in ("iterm", "terminal")}
        for k in cls.hosts:  # no terminal app is opened to attach
            terminals.DRIVERS[k].new_tab = lambda command: "ok"

    @classmethod
    def tearDownClass(cls):
        try:
            cls.drv.run("kill-server")
        except Exception:
            pass
        for k, f in cls.hosts.items():
            terminals.DRIVERS[k].new_tab = f
        shutil.rmtree(os.environ["TMUX_TMPDIR"], ignore_errors=True)
        if cls.old_tmpdir is None:
            os.environ.pop("TMUX_TMPDIR", None)
        else:
            os.environ["TMUX_TMPDIR"] = cls.old_tmpdir

    def wait_screen(self, tty, text):
        for _ in range(50):
            if text in self.drv.screen(tty):
                return True
            time.sleep(0.1)
        return False

    def test_session_lifecycle(self):
        self.assertEqual(self.drv.new_tab("echo mc-$((40+2))"), "ok")
        panes = self.drv.panes()
        self.assertEqual(len(panes), 1)
        tty, (pane, session) = next(iter(panes.items()))
        self.assertEqual(session, terminals.Tmux.SESSION)
        self.assertTrue(self.wait_screen(tty, "mc-42"))
        self.assertIs(terminals.of_tty(tty), self.drv)
        self.assertEqual(self.drv.type_line(tty, "echo typed-$((1+1))"), "ok")
        self.assertTrue(self.wait_screen(tty, "typed-2"))
        self.drv.set_color(tty, (214, 69, 47))
        self.assertIn("bg=#d6452f", self.drv.run("show-window-options", "-t", pane, "window-status-style"))
        self.drv.set_color(tty, None)
        self.assertEqual(self.drv.new_tab("true"), "ok")  # a second window in the same session
        self.assertEqual(len(self.drv.panes()), 2)
        self.assertEqual(self.drv.focus(tty), "ok")
        self.assertEqual(self.drv.close(tty), "ok")
        self.assertNotIn(tty, self.drv.panes())
        self.assertEqual(self.drv.type_line(tty, "x"), "notfound")


class ExitOnce(unittest.TestCase):
    """rules.md S-10: /exit goes into a session once; two lines for one tab do not interleave."""

    def setUp(self):
        actions._exits.clear()

    def test_a_second_close_types_nothing(self):
        typed = []
        with mock.patch.object(actions, "type_line", side_effect=lambda tty, text: typed.append((tty, text)) or "ok"):
            self.assertEqual(actions.send_exit("/dev/ttys001"), "ok")
            self.assertEqual(actions.send_exit("/dev/ttys001"), "ok")  # a double click
            self.assertEqual(actions.send_exit("/dev/ttys002"), "ok")  # another tab
        self.assertEqual(typed, [("/dev/ttys001", "/exit"), ("/dev/ttys002", "/exit")])
        with mock.patch.object(actions, "type_line", return_value="notfound"):
            self.assertEqual(actions.send_exit("/dev/ttys003"), "notfound")
        with mock.patch.object(actions, "type_line", return_value="ok") as tl:
            actions.send_exit("/dev/ttys003")  # nothing was typed the first time: it may try again
        tl.assert_called_once()
        actions._exits["/dev/ttys001"] -= actions.EXIT_ONCE + 1
        with mock.patch.object(actions, "type_line", return_value="ok") as tl:
            actions.send_exit("/dev/ttys001")  # later, a close again is typed
        tl.assert_called_once()

    def test_two_lines_for_one_tab_do_not_interleave(self):
        import threading as th
        keys, inside = [], th.Lock()

        class Drv:
            def type_line(self, tty, text):
                if not inside.acquire(blocking=False):
                    keys.append("interleaved")
                    return "ok"
                keys.append(text)
                time.sleep(0.2)
                inside.release()
                return "ok"
        with mock.patch.object(actions, "clear_input"), mock.patch.object(actions.terminals, "of_tty", return_value=Drv()):
            ts = [th.Thread(target=actions.type_line, args=("/dev/ttys009", x)) for x in ("a", "b")]
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(sorted(keys), ["a", "b"])


class UnsentDraft(unittest.TestCase):
    """rules.md S-10: the input box is emptied before the board types into it."""
    RULE = "─" * 60
    TOP = "─" * 48 + " fix login ─"

    def screen(self, *box):
        return "\n".join(["✻ Brewed for 5s · done 3:28 PM", " ", self.TOP, *box, self.RULE, "  repo │ main │ ██ 21%",
                          "  ⏵⏵ auto mode on (shift+tab to cycle)"])

    def draft(self, text):
        with mock.patch.object(actions, "screen", return_value=text):
            return actions.draft("/dev/ttys001")

    def test_draft(self):
        self.assertEqual(self.draft(self.screen("❯\xa0 ")), "")
        self.assertEqual(self.draft(self.screen("❯\xa0status of the release tests? ")), "status of the release tests?")
        self.assertEqual(self.draft(self.screen("❯\xa0first line", "  second line")), "first line   second line")
        self.assertEqual(self.draft(self.screen('❯\xa0Try "fix the build"')), "")  # a hint, not the user's text
        self.assertEqual(self.draft("❯ /color orange\n  ⎿ Session color set to: orange"), None)  # no input box seen
        with mock.patch.object(actions, "screen", side_effect=RuntimeError("no tab")):
            self.assertIsNone(actions.draft("/dev/ttys001"))

    def test_erased_first(self):
        keys = []

        class Drv:
            def erase(self, tty, n):
                keys.append(("erase", n))

            def type_line(self, tty, text):
                keys.append(("type", text))
                return "ok"
        with mock.patch.object(actions, "screen", return_value=self.screen("❯\xa0/er-posting ")), \
                mock.patch.object(actions.terminals, "of_tty", return_value=Drv()), mock.patch.object(actions.time, "sleep"):
            self.assertEqual(actions.send_exit("/dev/ttys001"), "ok")
        self.assertEqual(keys, [("erase", len("/er-posting") + 10), ("type", "/exit")])
        keys.clear()
        with mock.patch.object(actions, "screen", return_value=self.screen("❯\xa0 ")), \
                mock.patch.object(actions.terminals, "of_tty", return_value=Drv()):
            actions.type_line("/dev/ttys001", "/color red")
        self.assertEqual(keys, [("type", "/color red")])  # an empty box: nothing erased


class SessionsTab(unittest.TestCase):
    """The starter prompt with lines given (the Sessions tab's preview)."""

    def test_prompt_lines(self):
        issue = {"key": "ABC-1", "summary": "Do it", "url": "u", "type": "Bug", "status": "Open", "components": [], "description": ""}
        self.assertEqual(actions.task_prompt(issue, [], "en", lines=["Task {key}: {summary}", "{components_line}", "Go."]), "Task ABC-1: Do it\nGo.")


class Handoff(unittest.TestCase):
    """Splitting an issue of a session into its own session: the handoff, and the mark on the issue's chip."""

    def test_command_and_env(self):
        from unittest import mock
        from mycenter.services import connections
        from mycenter.sessions import handoff
        cmd = connections.claude.args(handoff.model(), fork_of="abc")
        for flag in ("--resume", "--fork-session", "--no-session-persistence", "--tools", "--strict-mcp-config"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--resume") + 1], "abc")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")  # no tools: it only writes
        self.assertEqual(cmd[cmd.index("--model") + 1], "haiku")
        self.assertIn("Russian", handoff.prompt("ABC-1", "ru"))
        # what the handoff really asks for: a fork of this session, run in its directory
        handoff._jobs[("abc", "ABC-1")] = {"state": "running"}
        with mock.patch.object(connections.claude, "ask", return_value=("the handoff", 0.0)) as ask:
            handoff._run("abc", "ABC-1", "/w", "ru")
        self.assertEqual((ask.call_args.kwargs.get("fork_of"), ask.call_args.kwargs.get("cwd")), ("abc", "/w"))
        self.assertEqual(ask.call_args.args[1:], ("haiku", handoff.TIMEOUT))
        self.assertEqual(handoff._jobs.pop(("abc", "ABC-1"))["text"], "the handoff")
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_CONFIG_DIR": "/c", "KEEP": "1"}):
            env = connections.claude.env()
        self.assertEqual(("CLAUDECODE" in env, "CLAUDE_CODE_ENTRYPOINT" in env, env.get("CLAUDE_CONFIG_DIR"), env.get("KEEP")), (False, False, "/c", "1"))

    def test_run_and_fallback(self):
        from unittest import mock
        from mycenter.sessions import handoff
        from mycenter.services import modelgate
        self.addCleanup(modelgate._states.clear)  # #801: its timed-out call closes the gate; the next module finds it open
        ok = subprocess.CompletedProcess([], 0, json.dumps({"result": "Why ABC-1 exists."}), "")
        with mock.patch.object(handoff.subprocess, "run", return_value=ok) as run:
            handoff._jobs[("s1", "ABC-1")] = {"state": "running", "started": time.time()}
            handoff._run("s1", "ABC-1", "/tmp", "en")
        self.assertEqual(handoff.status("s1", "ABC-1")["text"], "Why ABC-1 exists.")
        self.assertEqual(run.call_args.kwargs["cwd"], "/tmp")
        with mock.patch.object(handoff.subprocess, "run", side_effect=subprocess.TimeoutExpired("claude", 120)):
            handoff._jobs[("s2", "ABC-1")] = {"state": "running", "started": time.time()}
            handoff._run("s2", "ABC-1", "/tmp", "en")
        self.assertEqual(handoff.status("s2", "ABC-1")["state"], "failed")  # the page keeps the excerpts

    def test_excerpts(self):  # W-7: the draft handover: the parent's recap and what mentions the object
        from mycenter.sessions import handoff
        p = os.path.join(tempfile.mkdtemp(dir=TMP), "t.jsonl")
        recs = [{"type": "user", "message": {"content": "fix the build"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "I created ABC-7 for the flaky test."}]}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "ABC-7 waits for the vendor."}]}}]
        with open(p, "w") as f:
            f.write("\n".join(json.dumps(r) for r in recs))
        d = handoff.excerpts(p, "ABC-7", "Build fix", "We fixed the build.", "en")
        self.assertIn('"Build fix"', d)
        self.assertIn("We fixed the build.", d)
        self.assertIn("I created ABC-7 for the flaky test.", d)
        self.assertIn("ABC-7 waits for the vendor.", d)
        self.assertNotIn("fix the build", d)

    def test_own_sessions(self):  # W-8: the new session works on the object, the parent only mentions it
        from mycenter.sessions import fit
        from types import SimpleNamespace
        idx = SimpleNamespace(entries={})
        live = [{"entry": {"id": "p"}, "name": "ABC-1 parent"}, {"entry": {"id": "c"}, "name": "ABC-2 split off"}]
        st = {"tasks": {"ABC-1": ["p"], "ABC-2": ["c"]}}
        own = fit.own_sessions("p", ["ABC-1", "ABC-2", "ABC-3"], st, live, idx)
        self.assertEqual(set(own), {"ABC-2"})  # not its own key: that one is this session
        self.assertEqual((own["ABC-2"]["sid"], own["ABC-2"]["live"]), ("c", True))
        own = fit.own_sessions("p", ["ABC-2"], {"tasks": {}}, live, idx)  # no record (the Claude app): found by the name
        self.assertEqual(own["ABC-2"]["sid"], "c")

    def test_start_dir(self):  # the folder the session started in, not the last one it worked in
        from mycenter.sessions import handoff
        top = tempfile.mkdtemp(dir=TMP)
        p = os.path.join(top, "t.jsonl")
        with open(p, "w") as f:
            f.write(json.dumps({"type": "user", "cwd": top}) + "\n" + json.dumps({"type": "user", "cwd": "/gone/scratch"}) + "\n")
        self.assertEqual(handoff.start_dir(p, "/gone/scratch"), top)


class _PlacesBase(unittest.TestCase):
    """Temporary repositories, a temporary root and an empty registry of places."""

    def setUp(self):
        from mycenter.sessions import places, workspace
        self.p, self.ws = places, workspace
        top = tempfile.mkdtemp(dir=TMP)
        self.root, self.repos = os.path.join(top, "auto"), os.path.join(top, "src")
        self.cfg = dict(workspace.DEFAULTS, worktree_root=self.root, fetch=False)
        self.patch = mock.patch.object(workspace, "settings", return_value=self.cfg)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        from mycenter.sessions import actions as acts
        acts.update_state(lambda st: st.pop("places", None))

    def repo(self, name):
        path = os.path.join(self.repos, name)
        os.makedirs(path)
        git = lambda *a: subprocess.run(["git", *a], cwd=path, check=True, capture_output=True)
        git("init", "-q", "-b", "main")
        git("-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "first")
        subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=path, check=True, capture_output=True)
        return path


class Places(_PlacesBase):
    """Where a session works (docs/rules.md S-4..S-6, S-11)."""

    def test_a_place_is_named_and_found_again(self):  # S-11
        p = self.p.make(key="ABC-1")
        self.assertEqual(p, os.path.join(self.root, "ABC-1"))
        self.assertEqual(self.p.make(key="ABC-1"), p)  # every session of the task works in it
        self.assertEqual(self.p.registry()[p]["key"], "ABC-1")
        import datetime
        q = self.p.make(name="sonar flaky / retry")
        self.assertEqual(os.path.basename(q), datetime.date.today().isoformat() + "-sonar-flaky-retry")
        self.assertEqual(self.p.make(name="sonar flaky / retry"), q + "-2")  # without a task: always a new one
        os.makedirs(os.path.join(self.root, "ABC-9"))  # made before places
        self.assertEqual(self.p.for_key("ABC-9"), os.path.join(self.root, "ABC-9"))

    def test_a_place_holds_several_repositories(self):  # S-6: everything new only in a place
        a, b = self.repo("svc"), self.repo("lib")
        place = self.p.make(key="ABC-2")
        wa, wb = self.p.add_repo(place, a, "ABC-2"), self.p.add_repo(place, b, "ABC-2")
        self.assertEqual((wa, wb), (os.path.join(place, "svc"), os.path.join(place, "lib")))
        self.assertTrue(os.path.isfile(os.path.join(wa, ".git")))  # a worktree of the user's clone
        self.assertEqual(sorted(self.p.registry()[place]["repos"]), sorted([a, b]))
        legacy = os.path.join(self.root, "ABC-3")
        subprocess.run(["git", "worktree", "add", "--detach", legacy], cwd=a, check=True, capture_output=True)
        self.assertEqual(self.p.add_repo(legacy, a, "ABC-3"), legacy)  # a worktree made before places holds only its own
        from mycenter.settings.i18n import UserError
        with self.assertRaises(UserError) as cm:  # #849: another repository is never run in it
            self.p.add_repo(legacy, b, "ABC-3")
        self.assertEqual(cm.exception.code, "worktree_not_repo")

    def test_an_old_task_folder_is_checked_and_never_housekept(self):
        """#849: a folder of the root named after the task, with a clone of its own on main: asked for another clone or
        the branch "wanted", the user is told (nothing switched); found by its name, it is never housekeeping's."""
        from mycenter.settings.i18n import UserError
        other, mine = self.repo("other"), os.path.join(self.root, "ABC-1")
        subprocess.run(["git", "clone", "-q", other, mine], check=True, capture_output=True)
        place = self.p.make(key="ABC-1")
        self.assertEqual(place, mine)
        self.assertTrue(self.p.registry()[place]["adopted"])
        with self.assertRaises(UserError) as cm:
            self.p.add_repo(place, self.repo("svc"), "ABC-1")
        self.assertEqual(cm.exception.code, "worktree_not_repo")
        with self.assertRaises(UserError) as cm:
            self.p.add_repo(place, mine, "ABC-1", branch="wanted")
        self.assertEqual(cm.exception.code, "worktree_other_branch")
        with mock.patch.object(self.ws, "settings", return_value={"branch": {"bitbucket": "task/{key}"}}):
            with self.assertRaises(UserError) as cm:  # the template's branch, when none is asked for
                self.p.add_repo(place, mine, "ABC-1")
            self.assertEqual(cm.exception.code, "worktree_other_branch")
        self.assertEqual(self.p.add_repo(place, mine, "ABC-1"), place, "its own clone, no branch asked: reused")
        self.assertEqual(self.p.idle(1, [], {}, now=time.time() + 30 * 86400), [])
        made = self.p.make(key="ABC-11")
        self.assertFalse(self.p.registry()[made].get("adopted"), "made by the board: its own")

    def test_an_issue_session_checks_an_old_task_folder(self):
        """#855: the new-session dialog for an issue whose folder is a clone of another repository (where() leaves its
        "repo" empty then): Create tells the user, and no session starts there."""
        from mycenter.board import asks
        from mycenter.settings.i18n import UserError
        other, mine, svc = self.repo("other"), os.path.join(self.root, "ABC-1"), self.repo("svc")
        subprocess.run(["git", "clone", "-q", other, mine], check=True, capture_output=True)
        with mock.patch.object(asks.actions, "jira_issue", return_value={"key": "ABC-1", "summary": "x"}), \
             mock.patch.object(asks.repos, "where", return_value={"project": svc, "repo": None, "branch": None}), \
             mock.patch.object(asks.base, "task_notes", return_value=[]), mock.patch.object(asks.ops, "step"), \
             mock.patch.object(asks.actions, "launch", return_value="sid") as launch:
            with self.assertRaises(UserError) as cm:
                asks.create_issue_session("ABC-1", "place", None, "", None, None, "en")
            self.assertEqual(cm.exception.code, "worktree_not_repo")
            self.assertFalse(launch.called)
            asks.repos._kept.clear()  # the dialog asked again
            with mock.patch.object(asks.repos, "where", return_value={"project": mine, "repo": None, "branch": None}):
                asks.create_issue_session("ABC-1", "place", None, "", None, None, "en")
            self.assertEqual(launch.call_args[0][0], mine, "the facts point to the folder's own clone: it works there")

    def test_the_template_follows_the_clones_host(self):
        """#855: a caller that does not know the host (a Linear task) gets the template of its clone's remote: a GitHub
        clone's worktree is checked against branch.github, not branch.bitbucket."""
        from mycenter.settings.i18n import UserError
        clone = self.repo("svc")
        path = os.path.join(self.root, "L", "svc")
        subprocess.run(["git", "worktree", "add", "-q", "-b", "bb/ABC-6", path], cwd=clone, check=True, capture_output=True)
        tm = {"branch": {"github": "gh/{key}", "bitbucket": "bb/{key}"}, "fetch": False}
        with mock.patch.object(self.ws, "settings", return_value=tm), \
             mock.patch.object(self.ws.links, "repo_of", return_value={"host": "gh", "owner": "me", "repo": "svc"}):
            with self.assertRaises(UserError) as cm:
                self.ws.ensure_worktree(clone, path, "ABC-6")
            self.assertEqual(cm.exception.code, "worktree_other_branch")
            with self.assertRaises(UserError):
                self.ws.reuse(clone, path, "ABC-6")
            made = self.ws.ensure_worktree(clone, os.path.join(self.root, "M", "svc"), "ABC-7")
            head = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=made, capture_output=True, text=True).stdout.strip()
            self.assertEqual(head, "gh/ABC-7", "a new worktree takes the same template")
        with mock.patch.object(self.ws, "settings", return_value=tm):
            self.assertEqual(self.ws.ensure_worktree(clone, path, "ABC-6"), path, "no remote: the Bitbucket template, as before")

    def test_a_reused_worktree_is_on_the_templates_branch(self):
        """#849: with branch.github = "task/{key}", a worktree already there on another branch is not reused silently;
        one on the template's branch is."""
        from mycenter.settings.i18n import UserError
        clone = self.repo("svc")
        path = os.path.join(self.root, "T", "svc")
        subprocess.run(["git", "worktree", "add", "-q", "-b", "unrelated", path], cwd=clone, check=True, capture_output=True)
        with mock.patch.object(self.ws, "settings", return_value={"branch": {"github": "task/{key}"}, "fetch": False}):
            with self.assertRaises(UserError) as cm:
                self.ws.ensure_worktree(clone, path, "ABC-5", host="gh")
            self.assertEqual(cm.exception.code, "worktree_other_branch")
            subprocess.run(["git", "checkout", "-q", "-b", "task/ABC-5"], cwd=path, check=True, capture_output=True)
            self.assertEqual(self.ws.ensure_worktree(clone, path, "ABC-5", host="gh"), path)
            self.assertEqual(os.path.realpath(self.ws.ensure_worktree(clone, os.path.join(self.root, "U", "svc"), "ABC-5", host="gh")),
                             os.path.realpath(path), "the template's branch checked out elsewhere: work there")
        with mock.patch.object(self.ws, "settings", return_value={"fetch": False}):
            self.assertEqual(self.ws.ensure_worktree(clone, path, "ABC-5"), path, "no template: any branch")

    def test_my_project_is_left_as_it_is(self):  # S-5
        from mycenter.board import asks
        proj = self.repo("mine")
        with mock.patch.object(asks.actions, "jira_issue", return_value={"key": "ABC-4", "summary": "x"}), \
             mock.patch.object(asks.repos, "where", return_value={"project": proj, "repo": "mine", "branch": None}), \
             mock.patch.object(asks.places, "make") as make, mock.patch.object(self.ws, "ensure_worktree") as wt, \
             mock.patch.object(asks.actions, "launch", return_value="sid") as launch, mock.patch.object(asks.ops, "step"):
            asks.create_issue_session("ABC-4", "project", None, "", None, None, "en")
        self.assertFalse(make.called or wt.called)
        self.assertEqual(launch.call_args[0][0], proj)
        self.assertEqual(self.p.live_in(proj, [proj + "/sub", "/elsewhere", None]), [proj + "/sub"])

    def test_what_the_board_proposes(self):  # S-4: the project the facts point to, the task's place, who works there
        from mycenter.board import repos
        proj = self.repo("svc2")
        live = [{"entry": {"cwd": proj}}]
        with mock.patch.object(repos, "suggest_workspace", return_value={"clone": proj, "source": "pr", "pr": "u", "branch": "ABC-5"}), \
             mock.patch.object(core, "live_sessions", return_value=live):
            w = repos.where({"key": "ABC-5"})
            self.assertEqual((w["project"], w["source"], w["busy"], w["repo"], w["mode"]), (proj, "pr", 1, "svc2", "place"))
            self.assertEqual((w["place"], w["place_exists"]), (os.path.join(self.root, "ABC-5"), False))
            self.p.make(key="ABC-5")
            self.assertTrue(repos.where({"key": "ABC-5"})["place_exists"])


class PlacesEverywhere(_PlacesBase):
    """Every way the board starts a session for an object goes through places (S-4, S-6): a GitHub task, a pull
    request on its own branch, a new session by hand for a task the board found no folder for."""

    def test_a_github_task(self):
        from mycenter.board import asks
        clone = self.repo("app")
        with mock.patch.object(asks.repos, "clone_of", return_value=clone), mock.patch.object(asks.actions, "launch", return_value="s") as launch, \
             mock.patch.object(asks.actions, "in_app", return_value=False):
            asks.start_task({"src": "github", "key": "me/app#12", "slug": "app-12", "repo": "me/app", "summary": "x"}, "en")
        self.assertEqual(launch.call_args[0][0], os.path.join(self.root, "app-12", "app"))
        self.cfg["mode"] = "clone"
        with mock.patch.object(asks.repos, "clone_of", return_value=clone), mock.patch.object(asks.actions, "launch", return_value="s") as launch, \
             mock.patch.object(asks.actions, "in_app", return_value=False):
            asks.start_task({"src": "github", "key": "me/app#13", "slug": "app-13", "repo": "me/app", "summary": "x"}, "en")
        self.assertEqual(launch.call_args[0][0], clone)  # my project, as it is

    def test_a_pull_request_on_its_branch(self):
        from mycenter.board import asks
        clone = self.repo("svc3")
        subprocess.run(["git", "branch", "feat"], cwd=clone, check=True, capture_output=True)
        pr = {"key": "bb:P/svc3#7", "keys": ["ABC-7"], "repo": "svc3", "id": 7, "title": "t", "role": "author", "branch": "feat", "src": "BB", "project": "P", "url": "https://bb/P/svc3/7", "reasons": []}
        with mock.patch.object(asks.prs, "snapshot", return_value={"mine": [pr], "reviews": []}), mock.patch.object(asks.prs, "seen"), \
             mock.patch.object(asks.repos, "find_clone", return_value=clone), mock.patch.object(asks.actions, "launch", return_value="s") as launch:
            r = asks.pr_session({"key": pr["key"]}, "en")
        wt = os.path.join(self.root, "ABC-7", "svc3")
        self.assertEqual((r["cwd"], launch.call_args[0][0]), (wt, wt))
        head = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=wt, capture_output=True, text=True).stdout.strip()
        self.assertEqual(head, "feat")

    def test_several_objects(self):  # S-9: the issue, a pull request in another repository, another issue
        from mycenter.board import asks
        from mycenter.sessions import actions as acts
        svc, lib = self.repo("svc"), self.repo("lib")
        pr = {"key": "bb:P/lib#5", "keys": ["ABC-1"], "repo": "lib", "id": 5, "title": "lib fix", "url": "https://bb/P/lib/5", "branch": None, "src": "BB"}
        issues = {"ABC-1": {"key": "ABC-1", "summary": "main", "url": "u1"}, "ABC-2": {"key": "ABC-2", "summary": "other", "url": "u2"}}
        with mock.patch.object(asks.actions, "jira_issue", side_effect=lambda k: issues[k]), \
             mock.patch.object(asks.repos, "where", return_value={"project": svc, "repo": "svc", "branch": None}), \
             mock.patch.object(asks.prs, "snapshot", return_value={"mine": [pr], "reviews": []}), mock.patch.object(asks.repos, "find_clone", return_value=lib), \
             mock.patch.object(asks.base, "task_notes", return_value=[]), mock.patch.object(asks.ops, "step"), \
             mock.patch.object(asks.actions, "launch", return_value="sid9") as launch:
            asks.create_issue_session("ABC-1", "place", None, "", None, None, "en", also=["bb:P/lib#5", "ABC-2"])
        prompt = launch.call_args[1]["prompt"]
        self.assertIn("https://bb/P/lib/5", prompt)
        self.assertIn("ABC-2 other", prompt)
        self.assertTrue(os.path.isdir(os.path.join(self.root, "ABC-1", "lib")))  # the pull request's repository joined the place
        st = acts.load_state()
        self.assertIn("sid9", st["tasks"]["ABC-2"])
        self.assertIn("sid9", st["pr_sessions"]["bb:P/lib#5"])

    def test_a_task_with_no_folder_found(self):
        from mycenter.board import sessionops
        with mock.patch.object(sessionops.actions, "launch", return_value="s") as launch:
            sessionops.new_session({"place": True, "key": "ABC-8", "name": "ABC-8 fix"})
        self.assertEqual(launch.call_args[0][0], os.path.join(self.root, "ABC-8"))


class RemovingPlaces(_PlacesBase):
    """S-12: the user removes a place safely: what would be lost first, a confirmation for it, never under a live
    session, only the board's own; a worktree leaves its repository too."""

    def worktrees(self, clone):
        out = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=clone, capture_output=True, text=True).stdout
        return [os.path.realpath(x[9:]) for x in out.splitlines() if x.startswith("worktree ")]

    def test_a_clean_place_goes_with_its_worktree(self):
        clone = self.repo("svc")
        place = self.p.make(key="ABC-1")
        wt = self.p.add_repo(place, clone, "ABC-1")
        self.assertIn(os.path.realpath(wt), self.worktrees(clone))
        self.assertEqual(self.p.remove(place, []), {"removed": os.path.realpath(place)})
        self.assertFalse(os.path.exists(place))
        self.assertNotIn(os.path.realpath(wt), self.worktrees(clone))
        self.assertEqual(self.p.registry(), {})

    def test_what_would_be_lost_is_shown_first(self):
        clone = self.repo("svc")
        place = self.p.make(key="ABC-2")
        wt = self.p.add_repo(place, clone, "ABC-2")
        git = lambda *a: subprocess.run(["git", "-c", "user.email=a@example.com", "-c", "user.name=a", *a], cwd=wt, check=True, capture_output=True)
        git("commit", "-q", "--allow-empty", "-m", "not pushed")
        with open(os.path.join(wt, "draft.txt"), "w") as f:
            f.write("x")
        with open(os.path.join(place, "notes.md"), "w") as f:
            f.write("x")
        r = self.p.remove(place, [])
        self.assertEqual(r["lost"], [{"repo": "svc", "changes": 1, "commits": 1}, {"files": ["notes.md"], "n_files": 1}])
        self.assertTrue(os.path.isdir(place))  # nothing removed without the user's yes
        self.assertIn("removed", self.p.remove(place, [], confirm=True))
        self.assertFalse(os.path.exists(place))

    def test_a_closed_sessions_card_knows_its_place(self):
        """#493: the Archive's card of a session that worked in a place (or a folder in it) offers to remove it."""
        place = self.p.make(key="ABC-5")
        os.makedirs(os.path.join(place, "svc"))
        mine = os.path.join(self.root, "mine")
        os.makedirs(mine)
        self.assertEqual(self.p.of_cwd(place), place)
        self.assertEqual(self.p.of_cwd(os.path.join(place, "svc")), place)
        self.assertIsNone(self.p.of_cwd(mine))
        self.assertIsNone(self.p.of_cwd(place + "-other"))  # not a prefix of the name
        self.assertIsNone(self.p.of_cwd(None))
        from mycenter.board import base, views
        from mycenter.sessions import core
        e = core.Entry(id="c1", path="/x.jsonl")
        e.cwd, e.n_prompts, e.last_ts = os.path.join(place, "svc"), 1, "2026-12-27T10:00:00Z"
        f = core.Entry(id="c2", path="/y.jsonl")
        f.cwd, f.n_prompts, f.last_ts = mine, 1, "2026-12-27T09:00:00Z"
        with mock.patch.dict(base.INDEX.entries, {"c1": e, "c2": f}, clear=True):
            rows = {r["id"]: r for r in views.archive("", set())}
        self.assertEqual((rows["c1"]["place"], rows["c2"]["place"]), (place, None))

    def test_never_under_a_live_session_or_not_the_boards(self):
        from mycenter.settings.i18n import UserError
        place = self.p.make(key="ABC-3")
        with self.assertRaises(UserError):
            self.p.remove(place, [os.path.join(place, "sub")])
        mine = os.path.join(self.root, "mine")
        os.makedirs(mine)
        with self.assertRaises(UserError):
            self.p.remove(mine, [])
        self.assertTrue(os.path.isdir(place) and os.path.isdir(mine))

    def test_a_worktree_made_before_places(self):
        clone = self.repo("svc")
        old = os.path.join(self.root, "ABC-4")
        subprocess.run(["git", "worktree", "add", "--detach", old], cwd=clone, check=True, capture_output=True)
        self.assertEqual(self.p.make(key="ABC-4"), old)  # adopted, so it is the board's now
        self.assertEqual([x["name"] for x in self.p.listing([])], ["ABC-4"])
        self.assertIn("removed", self.p.remove(old, []))
        self.assertNotIn(os.path.realpath(old), self.worktrees(clone))


class Housekeeping(_PlacesBase):
    """S-13: the board removes its own places nobody has worked in for the days set, only when nothing would be lost."""
    DAY = 86400

    def aged(self, key, days_ago, repo=None):
        place = self.p.make(key=key)
        if repo:
            self.p.add_repo(place, repo, key)
        t = time.time() - days_ago * self.DAY
        from mycenter.sessions import actions as acts
        acts.update_state(lambda st: st["places"][place].__setitem__("created", t))
        for d, dirs, files in os.walk(place):
            for f in files + dirs:
                if os.utime in os.supports_follow_symlinks:  # Windows cannot set a link's own times
                    os.utime(os.path.join(d, f), (t, t), follow_symlinks=False)
                else:
                    os.utime(os.path.join(d, f), (t, t))
        os.utime(place, (t, t))
        return place

    def test_who_goes_and_who_stays(self):
        repo = self.repo("svc")
        old, new, busy, live, edited, dirty = (self.aged("OLD-1", 10), self.aged("NEW-1", 1), self.aged("BUSY-1", 10),
                                               self.aged("LIVE-1", 10), self.aged("EDIT-1", 10), self.aged("DIRTY-1", 10, repo))
        with open(os.path.join(edited, "notes.md"), "w") as f:
            f.write("today")
        with open(os.path.join(dirty, "svc", "draft.txt"), "w") as f:
            f.write("x")
        os.utime(os.path.join(dirty, "svc", "draft.txt"), (time.time() - 10 * self.DAY,) * 2)
        os.utime(edited, (time.time() - 10 * self.DAY,) * 2)
        r = self.p.housekeep(7, [os.path.join(live, "x")], {busy: time.time() - self.DAY})
        self.assertEqual(r["removed"], ["OLD-1"])
        self.assertEqual([k["name"] for k in r["kept"]], ["DIRTY-1"])  # old, but a change not committed
        self.assertFalse(os.path.exists(old))
        for p in (new, busy, live, edited, dirty):
            self.assertTrue(os.path.isdir(p), p)
        from mycenter.sessions import actions as acts
        self.assertEqual(acts.load_state()["places_removed"][0]["name"], "OLD-1")  # kept in the history

    def test_git_that_cannot_say_keeps_the_place(self):
        """ARCH-22 (#806): git status or git log failing (a broken repository, a lock, code 128) is not a clean
        working copy: the place stays, with why, and removing it asks the user first."""
        repo = self.repo("svc")
        old = self.aged("GIT-1", 10, repo)
        real = self.p._git
        for failing in ("status", "log"):
            broken = lambda cwd, *a, failing=failing: (128, "", "fatal: not a git repository") if a and a[0] == failing else real(cwd, *a)
            with mock.patch.object(self.p, "_git", broken):
                lost = self.p.check(old)
                self.assertEqual([x.get("unknown") for x in lost], ["fatal: not a git repository"], failing)
                r = self.p.housekeep(7, [], {})
                self.assertEqual((r["removed"], [k["name"] for k in r["kept"]]), ([], ["GIT-1"]), failing)
                self.assertIn("lost", self.p.remove(old, []))
            self.assertTrue(os.path.isdir(old), failing)

    def test_an_untracked_file_git_hides_is_seen(self):
        """#847: with status.showUntrackedFiles=no a new file is still something to lose; so is a local .env or
        database git ignores; a build output git ignores is not."""
        repo = self.repo("svc")
        old = self.aged("HIDE-1", 10, repo)
        wt = os.path.join(old, "svc")
        subprocess.run(["git", "config", "status.showUntrackedFiles", "no"], cwd=wt, check=True)
        with open(os.path.join(wt, "draft.txt"), "w") as f:
            f.write("x")
        self.assertEqual(self.p.check(old), [{"repo": "svc", "changes": 1, "commits": 0}])
        os.remove(os.path.join(wt, "draft.txt"))
        excl = os.path.join(old, "..", "HIDE-1-exclude")
        with open(excl, "w") as f:
            f.write(".env\n*.db\nbuild/\n")
        subprocess.run(["git", "config", "core.excludesFile", os.path.realpath(excl)], cwd=wt, check=True)
        os.makedirs(os.path.join(wt, "build"))
        with open(os.path.join(wt, "build", "out.o"), "w") as f:
            f.write("x")
        self.assertEqual(self.p.check(old), [], "a build output git ignores is not lost")
        for name in (".env", os.path.join("data", "local.db")):
            os.makedirs(os.path.dirname(os.path.join(wt, name)) or wt, exist_ok=True)
            with open(os.path.join(wt, name), "w") as f:
                f.write("x")
        lost = self.p.check(old)
        self.assertEqual(lost, [{"repo": "svc", "changes": 2, "commits": 0}])

    def test_an_agent_that_did_not_answer_keeps_every_place(self):
        """#847: while an agent does not answer, a place may hold a session of its: housekeeping removes none, and says
        why; removing one by hand asks first; who works where is read again just before each removal."""
        old = self.aged("BLIND-1", 10)
        r = self.p.housekeep(7, [], {}, blind={"codex"})
        self.assertEqual((r["removed"], r["kept"][0]["lost"]), ([], [{"agents": ["codex"]}]))
        self.assertEqual(self.p.remove(old, [], blind={"codex"}), {"lost": [{"agents": ["codex"]}]})
        self.assertTrue(os.path.isdir(old))
        r = self.p.housekeep(7, [], {}, fresh=lambda: ([], {"codex"}))  # it stopped answering after the look
        self.assertEqual(r["removed"], [])
        r = self.p.housekeep(7, [], {}, fresh=lambda: ([os.path.join(old, "x")], set()))  # a session started in it
        self.assertEqual(r["removed"], [])
        self.assertTrue(os.path.isdir(old))
        r = self.p.housekeep(7, [], {}, fresh=lambda: ([], set()))
        self.assertEqual(r["removed"], ["BLIND-1"])

    def test_the_board_tells_housekeeping_and_removal_who_did_not_answer(self):
        """#847: the board's housekeeping and the user's removal both get the agents that did not answer."""
        from mycenter.board import watch, repos
        old = self.aged("BLIND-2", 10)
        with mock.patch.object(watch.agents, "blind", return_value=frozenset({"codex"})), \
             mock.patch.object(watch.workspace, "settings", return_value={"housekeeping_days": 7}), \
             mock.patch.object(watch.agents, "live_sessions", return_value=[]):
            self.assertEqual(watch.housekeep_once()["removed"], [])
            self.assertEqual(repos.remove_place({"path": old}), {"lost": [{"agents": ["codex"]}]})
        self.assertTrue(os.path.isdir(old))

    def test_a_clone_of_its_own_is_never_housekept(self):
        """#857: a place registered before adopted folders were marked, holding a clone of its own (not a worktree):
        its branches and history would go with it: housekeeping keeps it and says why; removing it by hand asks first."""
        from mycenter.sessions import actions as acts
        old = self.aged("CLONE-1", 10)
        subprocess.run(["git", "clone", "-q", self.repo("svc"), os.path.join(old, "svc")], check=True, capture_output=True)
        t = time.time() - 10 * self.DAY
        for d, dirs, files in os.walk(old):
            for f in files + dirs:
                os.utime(os.path.join(d, f), (t, t), follow_symlinks=False) if os.utime in os.supports_follow_symlinks else None
        os.utime(old, (t, t))
        self.assertFalse(acts.load_state()["places"][old].get("adopted"))
        r = self.p.housekeep(7, [], {}, fresh=lambda: ([], set()))
        self.assertEqual((r["removed"], r["kept"][0]["lost"]), ([], [{"repo": "svc", "clone": True}]))
        self.assertEqual(self.p.remove(old, []), {"lost": [{"repo": "svc", "clone": True}]})
        self.assertTrue(os.path.isdir(os.path.join(old, "svc", ".git")))

    def test_the_last_look_before_a_removal_asks_the_agents_again(self):
        """#857: the look just before a removal is the agents' own, not the copy Codex keeps for a few seconds: a
        terminal started in the place since the first look keeps it."""
        from mycenter.board import watch
        old = self.aged("FRESH-1", 10)
        calls = []
        lives = iter([[], [{"entry": {"cwd": os.path.join(old, "x")}}]])
        with mock.patch.object(watch.agents, "blind", return_value=frozenset()), \
             mock.patch.object(watch.workspace, "settings", return_value={"housekeeping_days": 7}), \
             mock.patch.object(watch.agents, "forget", side_effect=lambda: calls.append("forget")), \
             mock.patch.object(watch.agents, "live_sessions", side_effect=lambda idx: (calls.append("look"), next(lives))[1]):
            self.assertEqual(watch.housekeep_once()["removed"], [])
        self.assertEqual(calls, ["look", "forget", "look"])
        self.assertTrue(os.path.isdir(old))

    def test_a_place_not_gone_is_not_reported_gone(self):
        """ARCH-22 (#806): the disk refused the removal: the place stays registered, is kept with why, and nothing in
        the history says it was removed."""
        from mycenter.settings.i18n import UserError
        from mycenter.sessions import actions as acts
        old = self.aged("STUCK-1", 10)
        with mock.patch("shutil.rmtree"):
            with self.assertRaises(UserError):
                self.p.remove(old, [])
            r = self.p.housekeep(7, [], {})
        self.assertEqual((r["removed"], [k["name"] for k in r["kept"]]), ([], ["STUCK-1"]))
        self.assertIn(os.path.realpath(old), {os.path.realpath(x) for x in self.p.registry()})
        self.assertFalse(acts.load_state().get("places_removed"))
        # something to lose turned up between the look and the removal: kept, never in the history as removed
        with mock.patch.object(self.p, "remove", return_value={"lost": [{"repo": "svc", "changes": 1, "commits": 0}]}):
            r = self.p.housekeep(7, [], {})
        self.assertEqual((r["removed"], r["kept"][0]["lost"][0]["changes"]), ([], 1))
        self.assertFalse(acts.load_state().get("places_removed"))

    def test_a_folders_last_activity_is_its_latest_sessions(self):
        """ARCH-22 (#806): two sessions in one folder: the later one's time, whatever order the index holds them in."""
        from mycenter.board import watch, base
        from mycenter.sessions import core
        for order in ((1, 2), (2, 1)):
            es = {}
            for n in order:
                e = core.Entry(id=f"s{n}", path=f"/{n}.jsonl")
                e.cwd, e.last_ts = "/w/place", ("2026-12-31T10:00:00Z" if n == 1 else "2026-01-01T10:00:00Z")
                es[e.id] = e
            with mock.patch.dict(base.INDEX.entries, es, clear=True), mock.patch.object(watch.agents, "live_sessions", return_value=[]):
                self.assertEqual(watch.activity()[1]["/w/place"], watch._epoch("2026-12-31T10:00:00Z"), order)

    def test_off(self):
        old = self.aged("OLD-2", 30)
        self.assertEqual(self.p.housekeep(0, [], {}), {"removed": [], "kept": []})
        self.assertTrue(os.path.isdir(old))


class AddingRepositories(_PlacesBase):
    """S-6: one more of the user's repositories in a place, from the list of places."""

    def test_add(self):
        from mycenter.board import repos
        from mycenter.settings.i18n import UserError
        a, b = self.repo("svc"), self.repo("lib")
        place = self.p.make(key="ABC-1")
        self.p.add_repo(place, a, "ABC-1")
        r = repos.add_place_repo({"path": place, "repo": b})
        self.assertEqual(r["cwd"], os.path.join(place, "lib"))
        self.assertEqual(sorted(self.p.listing([])[0]["repos"]), ["lib", "svc"])
        with self.assertRaises(UserError):
            repos.add_place_repo({"path": place, "repo": self.root})  # not a repository
        with self.assertRaises(UserError):
            repos.add_place_repo({"path": self.repos, "repo": b})  # not a place the board made
        old = os.path.join(self.root, "ABC-2")
        subprocess.run(["git", "worktree", "add", "--detach", old], cwd=a, check=True, capture_output=True)
        self.p.make(key="ABC-2")
        with self.assertRaises(UserError):
            repos.add_place_repo({"path": old, "repo": b})  # a worktree made before places holds only its own


class GoneDir(unittest.TestCase):
    """A closed session whose worktree was removed: its clone is found, and the worktree is made again at the same path."""

    def setUp(self):
        self.top = tempfile.mkdtemp(dir=TMP)
        self.clone = os.path.join(self.top, "src", "svc")
        git = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd or self.clone, check=True, capture_output=True)
        os.makedirs(self.clone)
        git("init", "-q", "-b", "main")
        git("-c", "user.email=a@example.com", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "first")
        git("branch", "feat")
        self.git = git

    def test_clone_for_takes_the_repo_folder_of_the_path(self):
        from mycenter.sessions import workspace
        other = os.path.join(self.top, "src", "other")
        os.makedirs(os.path.join(other, ".git"))
        path = os.path.join(self.top, "auto", "svc", "ABC-1")
        self.assertEqual(workspace.clone_for(path, [other, self.clone]), self.clone)
        self.assertIsNone(workspace.clone_for(os.path.join(self.top, "auto", "nope", "ABC-1"), [other, self.clone]))

    def test_restore_on_its_branch_or_detached(self):
        from unittest import mock
        from mycenter.sessions import workspace
        path = os.path.join(self.top, "auto", "svc", "ABC-1")
        self.git("worktree", "add", "-q", path, "feat")
        self.git("worktree", "remove", "--force", path)  # the worktree was removed; its branch stays
        with mock.patch.object(workspace, "settings", lambda: {"fetch": False}):
            self.assertEqual(workspace.restore_worktree(self.clone, path, "feat"), {"on": "feat"})
            self.assertTrue(os.path.isdir(path))
            shutil.rmtree(path)  # gone without "git worktree remove": its record stays until pruned
            with mock.patch.object(workspace, "_default_ref", lambda c: "main"):
                self.assertEqual(workspace.restore_worktree(self.clone, path, "no-such-branch"), {"on": "main"})
        self.assertTrue(os.path.isdir(path))

    def test_resume_asks_then_restores(self):  # W-6: not resumed blindly when its directory is gone
        from unittest import mock
        from mycenter.board import base, repos, sessionops
        path = os.path.join(self.top, "auto", "svc", "ABC-2")
        e = type("E", (), {"cwd": path, "branch": "HEAD", "title": "t", "ai_title": "", "model": None, "effort": None, "path": ""})()
        with mock.patch.dict(base.INDEX.entries, {"s1": e}), mock.patch.object(repos, "candidate_dirs", lambda: [self.clone]):
            self.assertEqual(repos.gone_dir("s1"), {"path": path, "clone": self.clone, "branch": None})
            with mock.patch.object(base.actions, "launch") as launch, mock.patch.object(repos.workspace, "restore_worktree") as rw:
                sessionops.resume_session("s1", restore="worktree")
            rw.assert_called_once_with(self.clone, path, None)
            self.assertEqual(launch.call_args[0][0], path)
            with mock.patch.object(base.actions, "launch"):
                sessionops.resume_session("s1", restore="empty")
            self.assertTrue(os.path.isdir(path))
            self.assertIsNone(repos.gone_dir("s1"))  # there now: nothing to ask


class ClipText(unittest.TestCase):
    """CARD-5: Claude's last text keeps its start (the result) and its end (a question); a long one loses its middle."""

    def test_clip(self):
        from mycenter.sessions import core
        self.assertEqual(core.clip_text("  short  "), "short")
        long = "RESULT first.\n\n" + "x" * 4000 + "\n\nShall I go on?"
        got = core.clip_text(long)
        self.assertTrue(got.startswith("RESULT first.") and got.endswith("Shall I go on?") and "\n\n…\n\n" in got)
        self.assertLessEqual(len(got), 3010)



if __name__ == "__main__":
    unittest.main()


class Quiet(unittest.TestCase):
    """M-11: how many days a live session is quiet, counted from its last word; under quiet_days it is not quiet."""

    def test_days(self):
        import datetime
        from mycenter.sessions.fit import quiet
        now = 1_800_000_000.0

        def iso(days):
            return datetime.datetime.fromtimestamp(now - days * 86400, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
        self.assertEqual(quiet(iso(4.5), now, 3), 4)
        self.assertEqual(quiet(iso(3), now, 3), 3)
        self.assertEqual(quiet(iso(2.9), now, 3), 0)
        self.assertEqual(quiet(iso(30), now, 0), 0)  # 0: never quiet
        self.assertEqual(quiet(None, now, 3), 0)
        self.assertEqual(quiet("not a time", now, 3), 0)


class Handover(unittest.TestCase):
    """W-10: a closed session is better handed over when it is old or its context was half full."""

    def test_old_or_full(self):
        import datetime, types
        from mycenter.sessions.fit import handover
        now = 1_800_000_000.0
        cfg = {"handover_days": 7, "context_window": {"default": 1000000, "claude-small": 200000}}

        def e(days, ctx=0, model="claude-opus"):
            ts = datetime.datetime.fromtimestamp(now - days * 86400, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            return types.SimpleNamespace(last_ts=ts, ctx=ctx, model=model)
        self.assertFalse(handover(e(2), now, cfg))
        self.assertTrue(handover(e(8), now, cfg))
        self.assertTrue(handover(e(1, 500000), now, cfg))
        self.assertFalse(handover(e(1, 400000), now, cfg))
        self.assertTrue(handover(e(1, 100000, "claude-small-1"), now, cfg))  # the model's own window
        self.assertFalse(handover(e(30), now, {**cfg, "handover_days": 0}))  # 0: age does not count


class OnePs(unittest.TestCase):
    """SPD-1 (#241): one ps for all the live sessions, shared by every reader for a short time."""

    def setUp(self):
        core._procs_kept.update(at=0.0, rows={})

    def test_twenty_sessions_one_ps(self):
        reg = tempfile.mkdtemp()
        os.makedirs(os.path.join(reg, "sessions"))
        pids = list(range(5001, 5021))
        for pid in pids:
            with open(os.path.join(reg, "sessions", f"{pid}.json"), "w") as f:
                json.dump({"pid": pid, "sessionId": f"s{pid}", "kind": "interactive", "cwd": "/w"}, f)
        calls = []
        def run(cmd, **kw):
            calls.append(cmd)
            asked = [int(p) for p in cmd[cmd.index("-p") + 1].split(",")]
            return mock.Mock(stdout="".join(f"{p} ttys{p % 100:03d} 1\n" for p in asked))
        idx = mock.Mock(find_path=lambda sid: None)
        try:
            with mock.patch.object(core, "CLAUDE", reg), mock.patch.object(core, "alive", lambda pid: True), \
                    mock.patch.object(core.subprocess, "run", run):
                for _ in range(3):  # the board, then the Radar's parts, in one refresh
                    live = core.live_sessions(idx)
                self.assertEqual(len(live), 20)
                self.assertEqual(len(calls), 1)  # main: 60 (one per session, per reader)
                self.assertEqual(sorted(s["tty"] for s in live)[0], "/dev/ttys001")
                with open(os.path.join(reg, "sessions", "5099.json"), "w") as f:  # a new session: asked again
                    json.dump({"pid": 5099, "sessionId": "new", "kind": "interactive", "cwd": "/w"}, f)
                self.assertEqual(len(core.live_sessions(idx)), 21)
                self.assertEqual(len(calls), 2)
                core._procs_kept["at"] -= core.PROC_TTL  # two seconds later: asked again
                core.live_sessions(idx)
                self.assertEqual(len(calls), 3)
        finally:
            shutil.rmtree(reg)
class KeptRemotes(unittest.TestCase):
    """SPD-2 (#242): a repository's origin is asked of git once and kept on disk by its git config's mtime."""

    def test_kept_across_restarts_until_the_config_changes(self):
        from mycenter.sessions import links
        repo = tempfile.mkdtemp()
        os.makedirs(os.path.join(repo, ".git"))
        cfg = os.path.join(repo, ".git", "config")
        open(cfg, "w").close()
        calls = []
        def run(cmd, timeout=20, env=None):
            calls.append(cmd)
            return "git@github.com:acme/runbooks.git\n"
        store = os.path.join(tempfile.mkdtemp(), "remotes.json")
        fresh = {"loaded": False, "map": {}, "dirty": False}
        try:
            with mock.patch.object(links, "_run", run), mock.patch.object(links, "REMOTES", store), \
                    mock.patch.dict(links._urls, fresh), mock.patch.dict(links._remote, {}, clear=True):
                self.assertEqual(links.repo_of(repo)["repo"], "runbooks")
                links.save_remotes()
                self.assertEqual(len(calls), 1)
                links._remote.clear(); links._urls.update(loaded=False, map={})  # a restart: only the file is left
                self.assertEqual(links.repo_of(repo)["owner"], "acme")
                self.assertEqual(len(calls), 1)  # main: git again
                os.utime(cfg, (1, 1))  # the remote changed
                links._remote.clear()
                links.repo_of(repo)
                self.assertEqual(len(calls), 2)
        finally:
            shutil.rmtree(repo)


class KeptIssue(unittest.TestCase):
    """SPD-3 (#242): Create takes the issue and its folders as the dialog showed them."""

    def test_create_does_not_ask_again(self):
        from mycenter.board import repos
        got = []
        issue = {"key": "PAY-1", "summary": "x"}
        with mock.patch.dict(repos._kept, {}, clear=True), \
                mock.patch.object(repos.actions, "jira_issue", lambda k: got.append(k) or issue), \
                mock.patch.object(repos, "where", lambda i: got.append("where") or {"project": "/w"}):
            repos.issue_where("PAY-1", fresh=True)  # the dialog
            self.assertEqual(repos.issue_where("pay-1"), (issue, {"project": "/w"}))  # Create
            self.assertEqual(got, ["PAY-1", "where"])
            repos._kept["PAY-1"] = (time.time() - repos.KEEP_ISSUE - 1,) + repos._kept["PAY-1"][1:]
            repos.issue_where("PAY-1")  # an old one: asked again
            self.assertEqual(len(got), 4)


class Fetches(unittest.TestCase):
    """SPD-5 (#243): fewer git fetches: none after a fresh clone, none for a branch with a worktree, one at a time per
    repository, one in the last minute serves."""

    def setUp(self):
        from mycenter.sessions import workspace
        self.ws = workspace
        workspace._fetched.clear()
        self.calls = []
        def git(clone, *args, timeout=30):
            self.calls.append(args[0])
            if args[0] == "fetch":
                time.sleep(0.2)
            return 0, "", ""
        self.elsewhere = tempfile.mkdtemp(dir=TMP)
        self.p = [mock.patch.object(workspace, "_git", git), mock.patch.object(workspace, "settings", lambda: {"fetch": True}),
                  mock.patch.object(workspace, "_worktrees", lambda c: {"feature/x": self.elsewhere}),
                  mock.patch.object(workspace, "_own", lambda c, p, b: p),
                  mock.patch.object(workspace, "_default_ref", lambda c: "origin/main")]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.ws._fetched.clear()

    def test_fetches(self):
        import threading
        root = tempfile.mkdtemp()
        try:
            self.assertEqual(self.ws.ensure_worktree(root, os.path.join(root, "a"), "PAY-1", branch="feature/x"), self.elsewhere)
            self.assertEqual(self.calls.count("fetch"), 0)  # the branch has a worktree: no fetch (main: one)
            ts = [threading.Thread(target=self.ws.fetch_origin, args=(root,)) for _ in range(3)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            self.assertEqual(self.calls.count("fetch"), 1)  # three askers at once: one fetch
            self.ws.ensure_worktree(root, os.path.join(root, "b"), "PAY-2")
            self.assertEqual(self.calls.count("fetch"), 1)  # a minute has not passed
            other = tempfile.mkdtemp()
            self.ws.fetched(other)  # just cloned
            self.ws.ensure_worktree(other, os.path.join(other, "c"), "PAY-3")
            self.assertEqual(self.calls.count("fetch"), 1)
            self.ws._fetched[os.path.realpath(root)] -= self.ws.FETCH_FRESH
            self.ws.fetch_origin(root)
            self.assertEqual(self.calls.count("fetch"), 2)
        finally:
            shutil.rmtree(root)


class Worktrees(unittest.TestCase):
    """#824: a task runs only in a worktree of its own repository, on its branch; a failed fetch is not kept as fresh;
    a changed origin is read again."""

    def git(self, d, *args):
        subprocess.run(["git", "-C", d, *args], check=True, capture_output=True)

    def setUp(self):
        from mycenter.sessions import workspace
        self.ws = workspace
        self.clone = tempfile.mkdtemp(dir=TMP)
        self.git(self.clone, "init", "-q", "-b", "main")
        self.git(self.clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "c")
        self.git(self.clone, "branch", "feature/x")
        self.p = mock.patch.object(workspace, "settings", lambda: {"fetch": False})
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_only_its_own_worktree(self):
        ws, root = self.ws, tempfile.mkdtemp(dir=TMP)
        plain = os.path.join(root, "plain")
        os.makedirs(plain)
        with self.assertRaises(i18n.UserError) as x:
            ws.ensure_worktree(self.clone, plain, "PAY-1")
        self.assertEqual(x.exception.code, "worktree_not_repo")
        other = tempfile.mkdtemp(dir=TMP)
        self.git(other, "init", "-q")
        with self.assertRaises(i18n.UserError) as x:
            ws.ensure_worktree(self.clone, other, "PAY-1")
        self.assertEqual(x.exception.code, "worktree_not_repo")
        wt = os.path.join(root, "wt")
        self.assertEqual(ws.ensure_worktree(self.clone, wt, "PAY-1", branch="feature/x"), wt)
        self.assertEqual(ws.ensure_worktree(self.clone, wt, "PAY-1", branch="feature/x"), wt, "its own: reused")
        self.assertEqual(ws.ensure_worktree(self.clone, wt, "PAY-1"), wt, "no branch asked: reused")
        with self.assertRaises(i18n.UserError) as x:
            ws.ensure_worktree(self.clone, wt, "PAY-1", branch="main")
        self.assertEqual(x.exception.code, "worktree_other_branch")
        self.assertEqual(os.path.realpath(ws.ensure_worktree(self.clone, os.path.join(root, "again"), "PAY-1", branch="feature/x")), os.path.realpath(wt),
                         "the branch's worktree elsewhere: there")
        shutil.rmtree(wt)  # vanished: git keeps its record (prunable), which holds the branch
        new = os.path.join(root, "new")
        self.assertEqual(ws.ensure_worktree(self.clone, new, "PAY-1", branch="feature/x"), new)
        self.assertTrue(os.path.isdir(new))

    def test_a_failed_fetch_is_not_fresh(self):
        ws = self.ws
        ws._fetched.clear()
        self.addCleanup(ws._fetched.clear)
        self.assertFalse(ws.fetch_origin(self.clone), "no origin: failed")
        self.assertNotIn(os.path.realpath(self.clone), ws._fetched)
        up = tempfile.mkdtemp(dir=TMP)
        self.git(up, "init", "-q", "--bare")
        self.git(self.clone, "remote", "add", "origin", up)
        self.assertTrue(ws.fetch_origin(self.clone), "tried again at once, and it works")
        self.assertIn(os.path.realpath(self.clone), ws._fetched)

    def test_a_changed_origin_is_read_again(self):
        from mycenter.sessions import links
        sub = os.path.join(self.clone, "src")
        os.makedirs(sub)
        with mock.patch.dict(links._remote, {}, clear=True), mock.patch.dict(links._urls, {"loaded": True, "map": {}, "dirty": False}):
            self.git(self.clone, "remote", "add", "origin", "https://github.com/acme/old.git")
            self.assertEqual(links.repo_of(self.clone)["repo"], "old")
            self.assertEqual(links.repo_of(sub)["repo"], "old")
            st = os.stat(os.path.join(self.clone, ".git", "config"))
            self.git(self.clone, "remote", "set-url", "origin", "https://github.com/acme/new.git")
            os.utime(os.path.join(self.clone, ".git", "config"), (st.st_atime, st.st_mtime + 5))
            self.assertEqual(links.repo_of(self.clone)["repo"], "new")
            self.assertEqual(links.repo_of(sub)["repo"], "new", "a folder inside: by its root's stamp")
            with mock.patch.object(links, "_run", side_effect=AssertionError("git asked again")):
                self.assertEqual(links.repo_of(sub)["repo"], "new", "unchanged: no git asked (SPD-2), inside a repository too")


class BoardActivity(unittest.TestCase):
    def test_request_after_a_short_confirmation(self):  # CARD-37
        from mycenter.sessions import focus
        row = {"entry": {"id": "no-key", "last_prompt": "да", "turns": [
            {"who": "you", "text": "Check imports"}, {"who": "claude", "text": "Now?"}, {"who": "you", "text": "да"}]}}
        focus.headlines([row], {})
        self.assertEqual(row["focus"], "Check imports")
        focus.headlines([row], {"no-key": {"task": "Import check"}})
        self.assertEqual(row["focus"], "Import check")

    def test_codex_parallel_calls_and_abort(self):
        from mycenter.sessions.codexlog import Log
        log, e = Log(), core.Entry(id="thread")
        log.state[e.id] = {"calls": {}}

        def feed(kind, **fields):
            log._feed(e, json.dumps({"type": "event_msg" if kind == "turn_aborted" else "response_item",
                                     "payload": {"type": kind, **fields}}).encode(), None)

        feed("function_call", call_id="a", name="exec_command", arguments=json.dumps({"cmd": "pytest private_path"}))
        self.assertEqual(e.pending_tool, "exec_command")
        self.assertNotIn("private_path", str(log.meta(e.id)))  # the tool's name only, never its arguments
        feed("custom_tool_call", call_id="b", name="apply_patch")
        self.assertEqual(e.pending_tool, "apply_patch")
        feed("custom_tool_call_output", call_id="b")
        self.assertEqual(e.pending_tool, "exec_command")
        feed("turn_aborted")
        self.assertIsNone(e.pending_tool)


class ReadersAtOnce(unittest.TestCase):
    """SPD-7 (#451): two readers of one transcript at once read each record once; the next answer is not skipped."""

    def test_the_answer_after_two_readers_is_read(self):
        import threading
        d = tempfile.mkdtemp(dir=TMP)
        path = os.path.join(d, "11111111-2222-3333-4444-555555555555.jsonl")
        rec = lambda **r: json.dumps({"timestamp": "2026-12-23T08:3%d:00Z" % len(r), **r}) + "\n"
        tool = rec(type="assistant", message={"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]})
        with open(path, "w") as f:
            f.write(rec(type="user", message={"content": "Post the worklogs"}) + tool * 20)
        index = core.Index()
        index.update_file(path)  # the reader knows the transcript so far
        with open(path, "a") as f:
            f.write(tool * 20)
        slow, feed = threading.Barrier(2, timeout=0.5), core.Entry.feed

        def feeding(e, r, rx):  # both readers are inside the same new records at once
            try:
                slow.wait()
            except threading.BrokenBarrierError:
                pass
            feed(e, r, rx)
        with mock.patch.object(core.Entry, "feed", feeding):
            ts = [threading.Thread(target=index.update_file, args=(path,)) for _ in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        with open(path, "a") as f:
            # the answer, then the records after it (the turn's end, the user's next message): past where a doubled offset points
            f.write(rec(type="assistant", message={"content": [{"type": "text", "text": "Post these 27 entries?"}]}) + tool * 30)
        e = index.update_file(path)
        self.assertEqual(e.offset, os.path.getsize(path))
        self.assertEqual(e.last_text, "Post these 27 entries?")


def Q(st, sid):
    """ASG-16: a session's queue as its texts (None when it has none)."""
    q = (st.get("pending") or {}).get(sid)
    return None if q is None else [x["text"] if isinstance(x, dict) else x for x in q]


def invariant(st):
    """ASG-16: what is wrong with where the tasks are: every queue entry has an id; an entry's assignment is an open one
    of that session; an open assignment's task is in exactly one place (a queue entry, a typing, a claim); a failed one
    has at most one entry on its card or a claim."""
    bad, lst = [], st.get("assignments", [])
    by = {a["id"]: a for a in lst}
    places = {}
    for sid, q in (st.get("pending") or {}).items():
        ids = [x.get("id") for x in q if isinstance(x, dict)]
        if len(ids) != len(set(ids)):
            bad.append(f"two entries of {sid} with one id")
        for x in q:
            if not isinstance(x, dict) or not x.get("id"):
                bad.append(f"entry with no id: {x!r}")
                continue
            if x.get("asg"):
                a = by.get(x["asg"])
                if not a or a["sid"] != sid or a["state"] != "queued":
                    bad.append(f"entry {x['text']!r} names {x['asg']} that is not queued for {sid}")
                places.setdefault(x["asg"], []).append("queue")
    for sid, t in (st.get("typing") or {}).items():
        if t.get("asg"):
            places.setdefault(t["asg"], []).append("typing")
    for a in lst:
        if a.get("claim"):
            places.setdefault(a["id"], []).append("claim")
        if a["state"] == "queued" and len(places.get(a["id"], [])) != 1:
            bad.append(f"queued {a['id']} ({a['rows']}) is in {places.get(a['id'], [])}")
        if a["state"] == "failed":
            n = sum(1 for x in (st.get("stranded") or {}).get(a["sid"], []) if x.get("asg") == a["id"]) + bool(a.get("claim"))
            if n > 1:
                bad.append(f"failed {a['id']} is on its card {n} times")
    return bad


class Assignments(unittest.TestCase):
    """ASG-1..ASG-5 (#693): a hand-over is an assignment of the board; what becomes of it is recorded where the queue
    is typed in, cleared, stranded or taken, matched by its text, never by a count."""

    def setUp(self):
        from mycenter.sessions import assignments
        self.asg = assignments
        self.broken, real = [], actions.update_state

        def checked(fn):  # ASG-16: after every write of the board's state, each task is in exactly one place
            r = real(fn)
            self.broken += invariant(actions.load_state())
            return r
        p = mock.patch.object(actions, "update_state", side_effect=checked)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.assertEqual(self.broken, [], "ASG-16: a task in no place or in two")

    def states(self, st):
        return [(a["sid"], a["rows"], a["state"]) for a in st["assignments"]]

    def test_each_way_a_queue_empties(self):
        from unittest import mock
        from mycenter.board import sessionops, asks
        st = {"pending": {"a": ["Fix the build", "/color red", "Other task"], "b": ["Review PR 5"], "c": ["Ship it"], "d": ["Look"]}}
        for sid, text, row in (("a", "Fix the build", "r1"), ("a", "Not yet queued", "r2"), ("b", "Review PR 5", "r3"),
                               ("c", "Ship it", "r4"), ("d", "Look", "r5")):
            self.asg.make(st, sid, "claude", "tab", text, row)
        st["pending"]["a"].remove("Other task")  # a text queued with no assignment: it settles none
        with mock.patch.multiple(actions, load_state=lambda: self.asg.normalize(st), update_state=lambda fn: fn(self.asg.normalize(st))), \
                mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep"), \
                mock.patch.object(asks.base, "find_live", return_value={"status": "busy"}):
            actions.run_pending({"a": {"tty": "/dev/ttys1", "status": "idle"}})
            sessionops.pending_clear({"sid": "b"})
            actions._gone["c"] = time.time() - 60
            actions.strand_gone({})
            self.assertEqual(asks.take_for_app("d"), ["Look"])
        self.assertEqual(self.states(st), [("a", ["r1"], "delivered"), ("a", ["r2"], "queued"), ("b", ["r3"], "cancelled"),
                                           ("c", ["r4"], "failed"), ("d", ["r5"], "delivered")])

    def test_the_same_text_twice_is_one_assignment(self):
        """The queue keeps a text once: two hand-overs of it to one session are one assignment knowing both rows."""
        st = {}
        a = self.asg.make(st, "a", "claude", "tab", "Fix it", "r1")
        b = self.asg.make(st, "a", "claude", "tab", "Fix it", "r2")
        self.assertIs(a, b)
        self.assertEqual(a["rows"], ["r1", "r2"])
        self.asg.settle(st, "a", ["Fix it"], "typed")
        c = self.asg.make(st, "a", "claude", "tab", "Fix it", "r3")  # typed in already: a new one
        self.assertIsNot(c, a)

    def test_ways_without_a_word_back(self):
        """ASG-2: Codex's own queue and a resumed session are sent, the app's paste copied: none is handed over until
        something says so, and no queue settles them."""
        st = {}
        for path in ("codex", "resume", "paste"):
            self.asg.make(st, path, "x", path, "T", path)
            self.asg.settle(st, path, ["T"], "typed")
        self.assertEqual([a["state"] for a in st["assignments"]], ["sent", "sent", "copying"])  # ASG-23: until the page says

    def test_kept_and_sent(self):
        """ASG-5: the last 300 of 30 days are kept; the page gets the open ones and the others of the last day, no text."""
        st, now = {"outcomes": {"x": []}}, 10_000_000
        self.asg.make(st, "old", "claude", "codex", "T", "r0", now=now - 31 * 86400)
        self.asg.make(st, "q", "claude", "tab", "T", "r1", now=now - 2 * 86400)
        self.asg.make(st, "d", "claude", "codex", "T", "r2", now=now - 2 * 86400)
        self.asg.make(st, "n", "claude", "codex", "T", "r3", now=now)
        self.assertNotIn("outcomes", st)
        self.assertEqual([a["sid"] for a in st["assignments"]], ["q", "d", "n"])
        got = self.asg.recent(st, now=now)
        self.assertEqual([a["sid"] for a in got], ["q", "n"])
        self.assertNotIn("text", got[0])
        for i in range(310):
            self.asg.copied(st, self.asg.make(st, f"s{i}", "claude", "paste", "T", None, now=now)["id"], True, now=now)  # copied: settled
        self.assertEqual(len(st["assignments"]), 300)

    def fresh(self):
        actions.update_state(lambda st: [st.pop(k, None) for k in ("assignments", "pending", "stranded", "typing", "outbox")])

    def mine(self):
        return [(a["sid"], a["path"], a["rows"], a["state"]) for a in actions.load_state().get("assignments", [])]

    def test_each_way_of_handing_end_to_end(self):
        """ASG-1, ASG-2, ASG-4 through ask_route and the board's real state: a tab's task is queued, then typed in; the
        Claude app's is queued, then taken by its Stop hook; an app session with no Stop hook is copied; a closed session
        is resumed with it (sent). Each answer carries its assignment, as the page gets it (no text hash)."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            r = asks.ask_route([{"sid": "t", "live": True, "tty": "/dev/ttys9"}], "Fix the build", "t", row="row:t")
        self.assertEqual((r["result"], r["assignment"]["state"], "text" in r["assignment"]), ("queued", "queued", False))
        self.assertEqual(actions.pending("t"), ["Fix the build"])
        with mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep"):
            actions.run_pending({"t": {"tty": "/dev/ttys9", "status": "idle"}})
        app = {"agent": "claude", "host": "app", "status": "busy", "tty": None, "pid": None, "bg": [], "entry": {"id": "c", "cwd": TMP}}
        asks._stop_hook["c"] = time.time()
        self.addCleanup(asks._stop_hook.pop, "c", None)
        with mock.patch.object(asks.base, "find_live", return_value=app):
            self.assertEqual(asks.ask_route([{"sid": "c", "live": True, "tty": None}], "Review", "c", row="row:c")["result"], "queued_app")
            self.assertEqual(asks.take_for_app("c"), ["Review"])
        with mock.patch.object(asks.base, "find_live", return_value={**app, "entry": {"id": "p"}}):
            r = asks.ask_route([{"sid": "p", "live": True, "tty": None}], "Look", "p", row="row:p")
        self.assertEqual((r["result"], r["text"]), ("in_app", "Look"))
        e = core.Entry(id="z", cwd=TMP)
        agent = mock.Mock(**{"in_app.return_value": False})
        agent.name = "claude"
        with mock.patch.dict(asks.base.INDEX.entries, {"z": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                mock.patch.object(asks.base, "find_live", return_value=None):
            self.assertEqual(asks.ask_route([{"sid": "z", "live": False}], "Go on", "z", row="row:z")["result"], "resumed")
        agent.launch.assert_called_once_with(TMP, resume="z", prompt="Go on")
        self.assertEqual(self.mine(), [("t", "tab", ["row:t"], "delivered"), ("c", "app", ["row:c"], "delivered"),
                                       ("p", "paste", ["row:p"], "copying"), ("z", "resume", ["row:z"], "sent")])

    def test_a_stranded_task_sent_again(self):
        """S-15 with ASG-1: a task that did not reach its session failed; sent again, it is a new assignment of its own,
        and the failed one stays failed."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": "g", "live": True, "tty": "/dev/ttys8"}], "Ship it", "g", row="row:g")
        actions._gone["g"] = time.time() - 60
        actions.strand_gone({})
        self.assertEqual(self.mine(), [("g", "tab", ["row:g"], "failed")])
        e = core.Entry(id="g", cwd=TMP)
        agent = mock.Mock(**{"in_app.return_value": False})
        agent.name = "claude"
        with mock.patch.dict(asks.base.INDEX.entries, {"g": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                mock.patch.object(asks.base, "find_live", return_value=None), mock.patch.object(asks.fit, "known", return_value=([e], {})):
            self.assertEqual(asks.stranded({"sid": "g", "text": "Ship it", "act": "send"})["result"], "resumed")
        self.assertEqual(self.mine(), [("g", "tab", ["row:g"], "failed"), ("g", "resume", ["row:g"], "sent")])  # ASG-10: its rows go with it

    def test_clearing_only_commands_settles_nothing(self):
        from mycenter.board import sessionops
        st = {"pending": {"d": ["/color red"]}}
        self.asg.make(st, "d", "claude", "tab", "/color red", "r")  # not a task: the queue's commands are no assignment's
        with mock.patch.multiple(actions, load_state=lambda: self.asg.normalize(st), update_state=lambda fn: fn(self.asg.normalize(st))):
            sessionops.pending_clear({"sid": "d"})
        self.assertEqual(st["assignments"][0]["state"], "queued")

    def test_what_needs_the_user(self):
        """ASG-7: not delivered with its task still on the card, or queued past STUCK with its task still queued, needs
        the user, however old; sent again, dropped, typed in or cleared, it does not."""
        now = 10_000_000
        st = {"pending": {"q": ["Wait"], "y": ["Young"]}, "stranded": {"f": [{"text": "Lost", "at": now}]}}
        q = self.asg.make(st, "q", "claude", "tab", "Wait", "rq", now=now - 3600)
        y = self.asg.make(st, "y", "claude", "tab", "Young", "ry", now=now - 600)
        f = self.asg.make(st, "f", "claude", "tab", "Lost", "rf", now=now - 3 * 86400)
        self.asg.settle(st, "f", ["Lost"], "stranded", now=now - 3 * 86400)
        c = self.asg.make(st, "c", "claude", "tab", "Cleared", "rc", now=now - 3 * 86400)
        self.asg.settle(st, "c", ["Cleared"], "cleared", now=now - 3 * 86400)
        self.assertEqual([self.asg.needs(st, a, now) for a in (q, y, f, c)], ["stuck", None, "failed", None])
        got = {a["sid"]: (a.get("needs"), a.get("needs_at")) for a in self.asg.recent(st, now)}
        self.assertEqual(got, {"q": ("stuck", now - 3600 + self.asg.STUCK), "y": (None, None), "f": ("failed", now - 3 * 86400)})
        st["stranded"] = {}  # sent again or dropped from the card
        self.assertIsNone(self.asg.needs(st, f, now))

    def test_your_turns_buttons(self):
        """ASG-7 through /api/assignments/act: a failed one is sent again (resumed: a new assignment) or dropped; a stuck
        one is taken off the queue (cancelled); one that needs nothing refuses."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            for sid, text in (("f", "Lost"), ("g", "Gone"), ("q", "Wait")):
                asks.ask_route([{"sid": sid, "live": True, "tty": "/dev/ttys7"}], text, sid, row="row:" + sid)
        for sid in "fg":
            actions._gone[sid] = time.time() - 60
        actions.strand_gone({})
        actions.update_state(lambda st: st["assignments"][2].update(at=time.time() - 3600))
        ids = [a["id"] for a in actions.load_state()["assignments"]]
        e = core.Entry(id="f", cwd=TMP)
        agent = mock.Mock(**{"in_app.return_value": False})
        agent.name = "claude"
        with mock.patch.dict(asks.base.INDEX.entries, {"f": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                mock.patch.object(asks.base, "find_live", return_value=None), mock.patch.object(asks.fit, "known", return_value=([e], {})):
            self.assertEqual(asks.assignment_act({"id": ids[0], "act": "send"})["result"], "resumed")
        self.assertEqual(asks.assignment_act({"id": ids[1], "act": "drop"})["result"], "dropped")
        self.assertEqual(asks.assignment_act({"id": ids[2], "act": "drop"})["result"], "dropped")
        st = actions.load_state()
        self.assertEqual(([a["state"] for a in st["assignments"]], Q(st, "q"), actions.stranded()),
                         (["failed", "failed", "cancelled", "sent"], None, {}))
        self.assertEqual([self.asg.needs(st, a) for a in st["assignments"]], [None] * 4)
        with self.assertRaises(asks.i18n.UserError):  # needs nothing any more
            asks.assignment_act({"id": ids[2], "act": "drop"})

    def test_then_its_sessions_turn(self):
        """ASG-8: handed over, working once its prompt is in the log (an older prompt is not it); an app session's once
        it works on; done when not busy with a mark of its own (kept), after QUIET with none, or when the session went
        away; sent (Codex, resumed) is confirmed the same way."""
        from datetime import datetime, timezone
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        T = 10_000_000
        st = {}
        tab = self.asg.make(st, "tab", "claude", "tab", "A", "r1", now=T, prompt0=T - 600)
        app = self.asg.make(st, "app", "claude", "app", "B", "r2", now=T)
        cx = self.asg.make(st, "cx", "codex", "codex", "C", "r3", now=T, prompt0=T - 600)
        quiet = self.asg.make(st, "q", "claude", "tab", "D", "r4", now=T, prompt0=T - 600)
        gone = self.asg.make(st, "g", "claude", "tab", "E", "r5", now=T, prompt0=T - 600)
        for sid, h in (("tab", "A"), ("app", "B"), ("q", "D"), ("g", "E")):
            self.asg.settle(st, sid, [h], "taken" if sid == "app" else "typed", now=T + 1)
        said = {"tab": "A", "cx": "C", "q": "D", "g": "E"}
        S = lambda status, prompt=None, mark=None, since=None, sid=None: {"status": status, "entry": {
            "last_prompt_ts": prompt and iso(prompt), "prompts": [[iso(prompt), core.prompt_key(said[sid])]] if prompt and sid else [],
            "turn_mark": mark and {"mark": mark, "since": iso(since)}}}
        # ASG-19: the same text, logged before the hand-over (older than its prompt0), is not its prompt
        live = {"tab": S("idle", T - 600, sid="tab"), "app": S("idle"), "cx": S("idle", T - 600, sid="cx"), "q": S("idle", T - 600, sid="q"),
                "g": S("idle", T - 600, sid="g")}
        self.asg.advance(st, live, now=T + 3)
        self.assertEqual([a["state"] for a in (tab, app, cx, quiet, gone)], ["delivered", "delivered", "sent", "delivered", "delivered"],
                         "an older prompt is not its own")
        live = {"tab": S("busy", T + 2, sid="tab"), "app": S("busy"), "cx": S("busy", T + 2, sid="cx"), "q": S("busy", T + 2, sid="q"),
                "g": S("busy", T + 2, sid="g")}
        self.asg.advance(st, live, now=T + 6)
        self.assertEqual({a["state"] for a in (tab, app, cx, quiet, gone)}, {"working"})
        live = {"tab": S("idle", T + 2, "👉", T + 10, "tab"), "app": S("waiting", None, "✅", T + 10), "cx": S("busy", T + 2, sid="cx"),
                "q": S("idle", T + 2, "💡", T - 100, "q")}  # q's mark is of an older turn; g went away
        self.asg.advance(st, live, now=T + 11)  # within QUIET of its start
        self.assertEqual([(a["state"], a.get("mark")) for a in (tab, app, cx, quiet, gone)],
                         [("done", "👉"), ("done", "✅"), ("working", None), ("working", None), ("done", None)])
        self.asg.advance(st, live, now=T + 11 + self.asg.QUIET)  # ASG-11: QUIET of quiet from its first quiet sample
        self.assertEqual((quiet["state"], quiet["mark"]), ("done", None))
        self.assertEqual(tab["history"][-1][0], "done")
        self.assertEqual(len(tab["history"]), 4, "queued, delivered, working, done: once each")

    def test_a_list_that_failed_ends_no_work(self):
        """AG-10 (#766): a Codex session missing from a list Codex did not give is not gone: its work goes on being
        working, and the next answer decides (here: it ended with a mark of its own)."""
        T = 1_000_000
        iso = lambda x: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(x))
        st: dict = {}
        cx = self.asg.make(st, "cx", "codex", "codex", "C", "r3", now=T, prompt0=T - 600)
        S = lambda status, mark=None: {"status": status, "entry": {"last_prompt_ts": iso(T + 2), "prompts": [[iso(T + 2), core.prompt_key("C")]],
                                                                   "turn_mark": mark and {"mark": mark, "since": iso(T + 50)}}}
        self.asg.advance(st, {"cx": S("busy")}, now=T + 5)
        self.assertEqual(cx["state"], "working")
        for k in range(3):  # Codex does not answer: the session is missing, its agent is blind
            self.assertFalse(self.asg.advance(st, {}, now=T + 10 + k * 600, blind=frozenset({"codex"})))
        self.assertEqual(cx["state"], "working")
        self.asg.advance(st, {}, now=T + 3000, blind=frozenset({"claude"}))  # another agent's blindness is not this one's
        self.assertEqual(cx["state"], "done", "known gone: done")
        cx2 = self.asg.make(st, "cx2", "codex", "codex", "C", "r4", now=T, prompt0=T - 600)
        live = {"cx2": S("busy")}; live["cx2"]["entry"]["prompts"] = [[iso(T + 2), core.prompt_key("C")]]
        self.asg.advance(st, live, now=T + 5)
        self.asg.advance(st, {}, now=T + 20, blind=frozenset({"codex"}))
        self.asg.advance(st, {"cx2": S("idle", "✅")}, now=T + 60)  # it answers again: the turn ended with its mark
        self.assertEqual((cx2["state"], cx2.get("mark")), ("done", "✅"))

    def test_working_ones_reach_the_page_and_are_watched(self):
        """ASG-5, ASG-8: a working one is sent however long ago it began; the board's loop moves them only when one may."""
        from mycenter.board import watch
        T = 10_000_000
        st = {}
        a = self.asg.make(st, "w", "claude", "codex", "T", "r", now=T - 3 * 86400)
        a["state"] = "working"
        self.assertEqual([x["sid"] for x in self.asg.recent(st, now=T)], ["w"])
        calls = []
        with mock.patch.multiple(actions, load_state=lambda: self.asg.normalize(st), update_state=lambda fn: calls.append(fn(self.asg.normalize(st)))):
            watch.watch_assignments({})
            self.assertEqual((a["state"], len(calls)), ("done", 1))
            watch.watch_assignments({})
            self.assertEqual(len(calls), 1, "nothing to move: the state is not written")

    def test_the_loop_asks_who_is_blind(self):
        """AG-10 (#766): the board's loop passes the agents whose list failed: a Codex session missing then is not gone."""
        from mycenter import agents
        from mycenter.board import watch
        T = 10_000_000
        st: dict = {}
        a = self.asg.make(st, "w", "codex", "codex", "T", "r", now=T - 60)
        a["state"] = "working"
        calls = []
        with mock.patch.multiple(actions, load_state=lambda: self.asg.normalize(st), update_state=lambda fn: calls.append(fn(self.asg.normalize(st)))):
            with mock.patch.object(agents, "blind", return_value=frozenset({"codex"})):
                watch.watch_assignments({})
                self.assertEqual((a["state"], calls), ("working", []))
                b = self.asg.make(st, "c", "claude", "tab", "U", "r2", now=T - 60)
                b["state"] = "working"  # Claude's list was given: its session is gone, and the state is written
                watch.watch_assignments({})
                self.assertEqual((a["state"], b["state"], len(calls)), ("working", "done", 1))
            with mock.patch.object(agents, "blind", return_value=frozenset()):
                watch.watch_assignments({})
            self.assertEqual(a["state"], "done")

    def test_what_it_is_about(self):
        """ASG-9: the PR's, mail's and item's titles are kept with the assignment."""
        from mycenter.board import asks
        got = []
        with mock.patch.object(asks, "ask_route", side_effect=lambda *a, **k: got.append(k.get("title")) or {"result": "queued", "sid": "s"}), \
                mock.patch.object(asks.views, "pr_view", return_value={"mine": [{"key": "o/r#5", "title": "Fix it", "sessions": [], "reasons": []}], "reviews": []}), \
                mock.patch.object(asks.views, "mail_view", return_value={"items": [{"id": "m1", "subject": "Release?", "sessions": []}]}), \
                mock.patch.object(asks.i18n, "pr_ask", return_value="t"), mock.patch.object(asks.i18n, "mail_ask", return_value="t"), \
                mock.patch.object(asks.prs, "seen"):
            asks.pr_ask({"key": "o/r#5"}, "en")
            asks.mail_ask({"id": "m1"}, "en")
        self.assertEqual(got, ["o/r#5: Fix it", "Release?"])
        st = {}
        self.assertEqual(self.asg.make(st, "s", "claude", "tab", "x", None, title="y" * 300)["title"], "y" * 120)

    def test_another_session(self):
        """ASG-9: "Another session…": a failed one's task goes to the session picked and leaves the card; a stuck one's
        leaves the queue (cancelled); the same session, or one that needs nothing, refuses."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": "f", "live": True, "tty": "/dev/ttys7"}], "Lost", "f", row="rf", title="PR 5")
            asks.ask_route([{"sid": "q", "live": True, "tty": "/dev/ttys6"}], "Wait", "q", row="rq")
        actions._gone["f"] = time.time() - 60
        actions.strand_gone({})
        actions.update_state(lambda st: st["assignments"][1].update(at=time.time() - 3600))
        f, q = [a["id"] for a in actions.load_state()["assignments"]]
        other = core.Entry(id="o", cwd=TMP)
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None), \
                mock.patch.object(asks.fit, "known", return_value=([other, core.Entry(id="f", cwd=TMP)], {"o": {"tty": "/dev/ttys5", "entry": {"id": "o"}}})), \
                mock.patch.object(asks.fit, "item", return_value={"sid": "o", "live": True, "tty": "/dev/ttys5"}):
            with self.assertRaises(asks.i18n.UserError):
                asks.assignment_act({"id": f, "act": "move", "to": "f"})
            self.assertEqual(asks.assignment_act({"id": f, "act": "move", "to": "o"})["result"], "queued")
            self.assertEqual(asks.assignment_act({"id": q, "act": "move", "to": "o"})["result"], "queued")
            with self.assertRaises(asks.i18n.UserError):
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
        st = actions.load_state()
        self.assertEqual([(a["sid"], a["state"], a["title"]) for a in st["assignments"]],
                         [("f", "failed", "PR 5"), ("q", "cancelled", ""), ("o", "queued", "PR 5"), ("o", "queued", "")])
        self.assertEqual((actions.stranded(), Q(st, "q"), Q(st, "o")), ({}, None, ["Lost", "Wait"]))

    def failed_and_stuck(self, title="PR 5", about="mail"):
        """One failed (its session went away) and one stuck (30+ min in a busy session's queue); their ids."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": "f", "live": True, "tty": "/dev/ttys7"}], "Lost", "f", row="rf", title=title, about=about)
            asks.ask_route([{"sid": "q", "live": True, "tty": "/dev/ttys6"}], "Wait", "q", row="rq", title="Q", about=about)
        actions._gone["f"] = time.time() - 60
        actions.strand_gone({})
        actions.update_state(lambda st: st["assignments"][1].update(at=time.time() - 3600))
        return [a["id"] for a in actions.load_state()["assignments"]]

    def to_o(self, **kw):
        from mycenter.board import asks
        live = {"agent": "claude", "host": "term", "tty": "/dev/ttys5", "status": "idle", "entry": {"id": "o", "cwd": TMP}, "bg": []}
        return mock.patch.multiple(asks.base, find_live=lambda sid: live if sid == "o" else None, **kw), \
            mock.patch.dict(asks.base.INDEX.entries, {"o": core.Entry(id="o", cwd=TMP)}), mock.patch.object(asks.actions, "focus")

    def test_a_retry_asks_the_sources_rule_again(self):
        """ASG-10: an assignment keeps its source; sent elsewhere, the source's rule is asked again: refused, the task is
        still on its card, as it was."""
        from mycenter.board import asks
        f, q = self.failed_and_stuck()
        self.assertEqual(actions.load_state()["assignments"][0]["src"], "mail")
        seen = []
        no = lambda agent, about: seen.append(about) or ("tg_agent", {"src": "Mail", "agents": "Codex"})
        a, b, c = self.to_o()
        with a, b, c, mock.patch.object(asks.textgate, "why_not", side_effect=no):
            with self.assertRaises(asks.i18n.UserError):
                asks.assignment_act({"id": f, "act": "move", "to": "o"})
            with self.assertRaises(asks.i18n.UserError):
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
        self.assertEqual(seen, ["mail", "mail"])
        st = actions.load_state()
        self.assertEqual(([x["text"] for x in actions.stranded("f")], Q(st, "q")), (["Lost"], ["Wait"]), "given back")
        self.assertEqual([self.asg.needs(st, x) for x in st["assignments"]], ["failed", "stuck"])

    def test_claimed_once(self):
        """ASG-10: a task moved elsewhere is taken off its queue first: a second click finds nothing, and the queue's
        typing, which read the queue before, does not type it into the first session."""
        from mycenter.board import asks
        f, q = self.failed_and_stuck()
        actions.queue_commands("q", ["Other"])  # typed first; the stuck one is moved meanwhile
        typed = []

        def type_line(tty, c):
            typed.append(c)
            if c == "Other":
                a, b, cc = self.to_o()
                with a, b, cc:
                    asks.assignment_act({"id": q, "act": "move", "to": "o"})
            return "ok"
        with mock.patch.object(actions, "type_line", side_effect=type_line), mock.patch.object(actions.time, "sleep"):
            actions.queue_commands("q", [])  # the queue: Wait, Other; Wait first
            actions.update_state(lambda st: st["pending"]["q"].reverse())
            actions.run_pending({"q": {"tty": "/dev/ttys6", "status": "idle"}})
        self.assertNotIn("Wait", typed[:typed.index("Other") + 2] if "Other" in typed else typed)
        self.assertEqual(typed.count("Wait"), 0, "moved: never typed into the first session")
        with self.assertRaises(asks.i18n.UserError):
            asks.assignment_act({"id": q, "act": "move", "to": "o"})
        st = actions.load_state()
        self.assertEqual(Q(st, "o"), ["Wait"])

    def test_copied_only_when_the_clipboard_took_it(self):
        """ASG-23 (#772): a text the board can only copy for the user is copying until the page says: copied when the
        clipboard took it; refused, it waits on the session's card (failed: Send again copies it again), once (a task
        sent again from its card stays there alone: cancelled); no word in HOLD: unsure, on the card."""
        from mycenter.board import asks
        T = 10_000_000
        st: dict = {}
        ok = self.asg.make(st, "p", "claude", "paste", "Look", "r1", now=T)
        no = self.asg.make(st, "p", "claude", "paste", "Fix", "r2", now=T)
        silent = self.asg.make(st, "p", "claude", "paste", "Wait", "r3", now=T)
        self.assertEqual([a["state"] for a in (ok, no, silent)], ["copying"] * 3)
        self.assertEqual(sorted(st["copying"].values()), ["Fix", "Look", "Wait"])
        self.assertTrue(self.asg.copied(st, ok["id"], True, now=T + 1))
        self.assertTrue(self.asg.copied(st, no["id"], False, now=T + 1))
        self.assertFalse(self.asg.copied(st, ok["id"], False, now=T + 2), "said once")
        self.assertEqual((ok["state"], no["state"]), ("copied", "failed"))
        self.assertEqual([x["text"] for x in st["stranded"]["p"]], ["Fix"])
        self.assertEqual(self.asg.needs(st, no), "failed")
        again = self.asg.make(st, "p", "claude", "paste", "Fix", "r2", now=T + 5)  # sent again from its card: refused again
        self.asg.copied(st, again["id"], False, now=T + 6)
        self.assertEqual((again["state"], [x["text"] for x in st["stranded"]["p"]]), ("cancelled", ["Fix"]))
        self.asg.advance(st, {}, now=T + 10)
        self.assertEqual(silent["state"], "copying", "within HOLD")
        self.asg.advance(st, {}, now=T + self.asg.HOLD + 1)
        self.assertEqual((silent["state"], [x["text"] for x in st["stranded"]["p"]]), ("unsure", ["Fix", "Wait"]))
        self.assertNotIn("copying", st)
        self.fresh()
        actions.update_state(lambda s: self.asg.make(s, "q", "claude", "paste", "Go", "r", now=T))
        aid = actions.load_state()["assignments"][-1]["id"]
        self.assertEqual(asks.assignment_copied({"id": aid, "ok": True}), {"ok": True})
        self.assertEqual(actions.load_state()["assignments"][-1]["state"], "copied")

    def test_a_paste_keeps_the_task(self):
        """ASG-10: to a session the board can only copy a text for, a failed one goes (copied) and stays on its card
        (nothing says the paste happened), a stuck one is refused and stays queued."""
        from mycenter.board import asks
        f, q = self.failed_and_stuck()
        app = {"agent": "claude", "host": "app", "tty": None, "status": "idle", "entry": {"id": "o", "cwd": TMP}, "bg": [], "app_id": "x"}
        with mock.patch.object(asks.base, "find_live", side_effect=lambda sid: app if sid == "o" else None), \
                mock.patch.dict(asks.base.INDEX.entries, {"o": core.Entry(id="o", cwd=TMP)}):
            self.assertEqual(asks.assignment_act({"id": f, "act": "move", "to": "o"})["result"], "in_app")
            with self.assertRaises(asks.i18n.UserError) as e:
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
        self.assertEqual(e.exception.code, "asg_paste")
        st = actions.load_state()
        self.assertEqual(([x["text"] for x in actions.stranded("f")], Q(st, "q")), (["Lost"], ["Wait"]))
        self.assertEqual([(x["sid"], x["state"], x["rows"]) for x in st["assignments"]][2], ("o", "copying", ["rf"]))

    def test_no_move_while_it_is_typed(self):
        """ASG-13: a queued task is taken off the queue before it is typed: a move while it is typed finds nothing; one
        typed is settled; one that could not be typed is back at the queue's head."""
        from mycenter.board import asks
        _, q = self.failed_and_stuck()
        got = []

        def typing(tty, text):  # the user clicks "Another session" while the text is typed
            with self.assertRaises(asks.i18n.UserError) as e:
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
            got.append((e.exception.code, actions.load_state()["typing"]["q"]["text"]))
            return "notfound" if len(got) == 1 else "ok"
        live = {"q": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "q"}}}
        with mock.patch.object(actions, "type_line", side_effect=typing), mock.patch.object(actions.time, "sleep"):
            actions.run_pending(live)
            st = actions.load_state()
            self.assertEqual((got, Q(st, "q"), "typing" in st), ([("strand_gone", "Wait")], ["Wait"], False), "back")
            actions.run_pending(live)
        st = actions.load_state()
        self.assertEqual((len(got), "q" in st.get("pending", {}), st["assignments"][1]["state"]), (2, False, "delivered"))

    def test_typing_that_fails_or_is_queued_again(self):
        """ASG-14: a terminal error while a task is typed gives it back at the queue's head; one reservation per session
        at a time; the same text queued again while the board waits after typing is a new task, not taken as typed."""
        _, q = self.failed_and_stuck()
        live = {"q": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "q"}}}
        with mock.patch.object(actions, "type_line", side_effect=RuntimeError("iTerm2 did not answer")), self.assertRaises(RuntimeError):
            actions.run_pending(live)
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), "typing" in st), (["Wait"], False))
        st = {"pending": {"t": ["A", "B"]}}
        self.assertTrue(self.asg.reserve(st, "t", "A"))
        self.assertFalse(self.asg.reserve(st, "t", "B"), "one at a time: A's is not written over")

        def again(_):  # the same task handed over once more during the pause after typing
            actions.update_state(lambda st: st.setdefault("pending", {}).setdefault("q", []).append("Wait"))
        with mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep", side_effect=again):
            actions.run_pending(live)
        self.assertEqual(Q(actions.load_state(), "q"), ["Wait"], "queued again: still to be typed")

    def test_close_all_waits_for_the_typing(self):
        """ASG-14: a session whose task is being typed has work still to do: Close all does not close it yet."""
        from mycenter.board import power
        self.fresh()
        actions.update_state(lambda st: st.update(power_off={"closing": ["z"]}, typing={"z": {"text": "Go", "at": time.time()}}))
        s = {"tty": "/dev/ttys4", "status": "idle", "entry": {"id": "z"}, "bg": []}
        with mock.patch.object(power, "_close", return_value="ok") as close:
            power.power_tick({"z": s})
            self.assertFalse(close.called)
            actions.update_state(lambda st: st.pop("typing"))
            power.power_tick({"z": s})
            self.assertTrue(close.called)
        actions.update_state(lambda st: st.pop("power_off", None))

    def test_close_all_acts_only_on_what_is_known_now(self):
        """ARCH-22 (#814): Close all closes a session only on today's facts: not on a status its agent last gave (stale:
        Codex stopped answering; idle then may be working now), not while a task is still going to it (the outbox),
        and a session missing from a blind agent's list is not crossed off as gone."""
        from mycenter.board import power
        from mycenter import agents
        self.fresh()
        s = {"tty": "/dev/ttys4", "status": "idle", "entry": {"id": "z"}, "bg": [], "agent": "codex"}
        actions.update_state(lambda st: st.update(power_off={"closing": ["z"]}))
        with mock.patch.object(power, "_close", return_value="ok") as close:
            power.power_tick({"z": {**s, "stale": True}})
            self.assertFalse(close.called, "stale")
            actions.update_state(lambda st: st.update(outbox={"o1": {"id": "o1", "sid": "z", "text": "Go"}}))
            power.power_tick({"z": s})
            self.assertFalse(close.called, "a send still going")
            actions.update_state(lambda st: st.pop("outbox"))
            power.power_tick({"z": s})
            self.assertTrue(close.called)
        from mycenter.sessions import core
        e = core.Entry(id="y", path="/y.jsonl")
        e.agent = "codex"
        actions.update_state(lambda st: st.update(power_off={"closing": ["y"]}))
        with mock.patch.dict(power.base.INDEX.entries, {"y": e}), mock.patch.object(agents, "blind", return_value=frozenset({"codex"})):
            power.power_tick({})
        self.assertEqual(actions.load_state()["power_off"]["closing"], ["y"], "blind: not known to be gone")
        with mock.patch.dict(power.base.INDEX.entries, {"y": e}), mock.patch.object(agents, "blind", return_value=frozenset()):
            power.power_tick({})
        self.assertEqual(actions.load_state()["power_off"]["closing"], [], "its agent answered: gone")
        actions.update_state(lambda st: st.pop("power_off", None))

    def dead_board(self):
        """ASG-17: a lease's holder as a board that was stopped: another run, in a process that is gone."""
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        return {"run": "stopped", "pid": p.pid}

    def test_a_live_claim_is_not_recovered(self):
        """ASG-14, ASG-17: a claim this board is still in the middle of (a slow resume, a laptop asleep: the wall clock
        jumps, the board's own does not) is not given back until its own time is up; another board still running keeps
        its claim until its time is up by the wall clock; one given back is not released, nor given back again, by an
        older token."""
        T = time.time()
        st = {"pending": {"q": ["Wait"]}}
        a = self.asg.make(st, "q", "claude", "tab", "Wait", None, now=T - 3600)
        self.asg.claim(st, a["id"], now=T, token="t1")
        self.assertFalse(self.asg.recover(st, now=T + 10 * self.asg.TTL), "asleep: the wall clock jumped")
        with mock.patch.object(self.asg.time, "monotonic", return_value=time.monotonic() + self.asg.TTL + 1):
            self.assertTrue(self.asg.recover(st, now=T + 1), "not renewed: its holder stopped")
        self.asg.claim(st, a["id"], now=T, token="t0")
        a["claim"]["lease"].update(run="other", pid=os.getppid())  # another board, still running
        self.assertFalse(self.asg.recover(st, now=T + 10))
        self.assertTrue(self.asg.recover(st, now=T + self.asg.TTL + 1), "the other board did not renew it")
        self.asg.claim(st, a["id"], now=T, token="t1")
        del a["claim"]["lease"]  # a claim from before leases (0.9.29)
        self.assertFalse(self.asg.recover(st, now=T + 10))
        self.assertTrue(self.asg.recover(st, now=T + self.asg.CLAIM_AGE + 1))
        self.asg.claim(st, a["id"], now=T, token="t2")
        self.asg.give_back(st, a["id"], "t1")
        self.asg.release(st, a["id"], "t1")
        self.assertEqual((Q(st, "q"), a["claim"]["token"]), (None, "t2"))

    def test_a_move_keeps_every_source_and_the_prompt_before(self):
        """ASG-14: moved, the new assignment keeps every source its text came from and each marks the session; its
        prompt0 is the session's last prompt before the send (Codex may log the task's own at once)."""
        from mycenter.board import asks
        from mycenter.agents import textgate
        _, q = self.failed_and_stuck()
        actions.update_state(lambda st: st["assignments"][1].update(src=["mail", "teams"]))
        cx = {"agent": "codex", "host": "term", "tty": "/dev/ttys5", "status": "idle", "entry": {"id": "o", "cwd": TMP, "last_prompt_ts": "2026-12-29T10:00:00Z"}, "bg": []}
        sent = lambda sid, texts: cx["entry"].update(last_prompt_ts="2026-12-29T10:05:00Z")
        marks = []
        with mock.patch.object(asks.base, "find_live", side_effect=lambda sid: cx if sid == "o" else None), \
                mock.patch.object(asks.agents.codex, "send", side_effect=sent), mock.patch.object(textgate, "why_not", return_value=None), \
                mock.patch.object(textgate, "mark", side_effect=lambda sid, src: marks.append(src)), \
                mock.patch.object(asks.agents.codex, "capabilities", return_value={"send"}):
            asks.assignment_act({"id": q, "act": "move", "to": "o"})
        new = actions.load_state()["assignments"][-1]
        self.assertEqual((new["sid"], self.asg.srcs_of(new), new["prompt0"]), ("o", ["mail", "teams"], self.asg._ts("2026-12-29T10:00:00Z")))
        self.assertEqual(marks, ["mail", "teams"])

    def test_a_closed_codex_app_session_gets_it(self):
        """ASG-14: a closed Codex session resumed in its app gets the text in its queue: sent, not copied; a failed task
        moved there leaves its card."""
        from mycenter.board import asks
        f, _ = self.failed_and_stuck()
        with mock.patch.object(asks.base, "find_live", return_value=None), \
                mock.patch.dict(asks.base.INDEX.entries, {"o": core.Entry(id="o", cwd=TMP, agent="codex", n_prompts=1)}), \
                mock.patch.object(asks.agents.codex, "in_app", return_value=True), mock.patch.object(asks.agents.codex, "on", return_value=True), \
                mock.patch.object(asks.agents.codex, "launch") as launch:
            r = asks.assignment_act({"id": f, "act": "move", "to": "o"})
        self.assertTrue(launch.called)
        st = actions.load_state()
        self.assertEqual((r["result"], st["assignments"][-1]["path"], st["assignments"][-1]["state"], actions.stranded("f")), ("resumed", "codex", "sent", []))

    def test_each_row_its_own_hand_over(self):
        """ASG-14: a row joining a queued task does not take back the task's other rows from where they went since."""
        st = {}
        a = self.asg.make(st, "s", "claude", "tab", "Do", "x", now=100)
        self.asg.make(st, "s", "claude", "tab", "Do", "y", now=300)
        self.assertEqual(a["handed"], {"x": 100, "y": 300})

    def test_a_board_stopped_mid_move_does_not_duplicate(self):
        """ASG-15: a move lets go of its task in the write that queues it at the target: a board stopped right after that
        write has the task once, at the target, and nothing is given back to its old queue later."""
        from mycenter.board import asks
        _, q = self.failed_and_stuck()
        writes = []
        real = actions.update_state

        def counted(fn):
            r = real(fn)
            writes.append(actions.load_state())
            return r
        a, b, c = self.to_o()
        with a, b, c, mock.patch.object(asks.actions, "update_state", side_effect=counted), \
                mock.patch.object(asks.agents.claude, "focus", side_effect=KeyboardInterrupt):  # the board stops here
            with self.assertRaises(KeyboardInterrupt):
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
        for w in writes:  # no write has the target's assignment without its queue's text, or without the source let go
            there = any(x["sid"] == "o" for x in w["assignments"])
            self.assertEqual(("o" in w.get("pending", {}), w["assignments"][1].get("claim") is None), (there, there))
        st = writes[-1]
        self.assertEqual((Q(st, "o"), Q(st, "q"), st["assignments"][1].get("claim")), (["Wait"], None, None))
        self.assertFalse(self.asg.recover(st, time.time() + 3600), "nothing to give back")

    def test_an_app_queue_task_is_one_write(self):
        """ASG-15: a task queued for the Claude app's Stop hook is recorded with its queue's text in one write."""
        from mycenter.board import asks
        self.fresh()
        writes, real = [], actions.update_state

        def counted(fn):
            r = real(fn)
            writes.append(actions.load_state())
            return r
        lv = {"status": "busy", "entry": {"id": "p"}}
        with mock.patch.object(asks.base, "find_live", return_value=lv), mock.patch.dict(asks._stop_hook, {"p": time.time()}), \
                mock.patch.object(asks.actions, "update_state", side_effect=counted):
            self.assertEqual(asks.queue_for_app("p", "Do")["result"], "queued_app")
        self.assertEqual([(len(w.get("assignments", [])), Q(w, "p")) for w in writes], [(1, ["Do"])])

    def test_a_command_never_goes_to_an_app_queue(self):
        """#820: a slash command to a busy Claude app session is not queued for its Stop hook (which cannot run it, and
        dropped it): the page copies it; one queued before stays in its queue, in sight, never dropped."""
        from mycenter.board import asks
        self.fresh()
        lv = {"status": "busy", "entry": {"id": "p"}}
        with mock.patch.object(asks.base, "find_live", return_value=lv), mock.patch.dict(asks._stop_hook, {"p": time.time()}):
            self.assertIsNone(asks.queue_for_app("p", "/compact"))
            self.assertIsNone(Q(actions.load_state(), "p"))
            actions.update_state(lambda st: actions.enqueue(st, "p", ["/compact", "Do"]))
            self.assertEqual(asks.take_for_app("p"), ["Do"])
        self.assertEqual(Q(actions.load_state(), "p"), ["/compact"])

    def hand(self, sid, text):
        from mycenter.board import asks
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": sid, "live": True, "tty": "/dev/ttys6"}], text, sid, row="r-" + text)

    def test_a_lease_is_renewed_while_its_work_runs(self):
        """ASG-17: a move or a typing slower than a lease's time keeps its lease: its holder renews it; once the work
        ends, renewing stops."""
        self.fresh()
        self.hand("q", "Slow")
        # a lease of 1.2 s renewed every 0.4 s: a busy CI machine may hold the renewing thread for a while (#838: 0.3 s
        # failed on Windows), not for 0.8 s
        ttl = 1.2
        with mock.patch.object(self.asg, "TTL", ttl):
            eid = actions.update_state(lambda st: self.asg.reserve(st, "q", "Slow"))
            with actions.holding("typing", ("q", eid)):
                time.sleep(2 * ttl)
                self.assertFalse(self.asg.recover(actions.load_state(), time.time()), "renewed: not recovered")
            after = actions.load_state()["typing"]["q"]["lease"]
            time.sleep(ttl)
            self.assertEqual(actions.load_state()["typing"]["q"]["lease"], after, "the work over: renewing stopped")
            self.assertTrue(self.asg.recover(actions.load_state(), time.time()), "not renewed: recovered")

    def test_a_late_holder_touches_only_its_own(self):
        """ASG-17: a holder that comes back after its lease was recovered (its typing settled, another reserved since;
        its claim given back and made again) touches neither: the task stays in one place."""
        self.fresh()
        self.hand("q", "One")
        self.hand("q", "Two")
        e1 = actions.update_state(lambda st: self.asg.reserve(st, "q", "One"))
        late = mock.patch.object(self.asg.time, "monotonic", return_value=time.monotonic() + self.asg.TTL + 1)
        with late:
            actions.update_state(lambda st: self.asg.recover(st, time.time()))
        e2 = actions.update_state(lambda st: self.asg.reserve(st, "q", "Two"))
        actions.update_state(lambda st: self.asg.done_typing(st, "q", False, eid=e1))  # One's holder, late
        st = actions.load_state()
        self.assertEqual((st["typing"]["q"]["entry"]["id"], [a["state"] for a in st["assignments"]]), (e2, ["delivered", "queued"]))
        actions.update_state(lambda st: self.asg.renew(st, "typing", ("q", e1)))
        self.assertEqual(actions.load_state()["typing"]["q"]["lease"], st["typing"]["q"]["lease"], "nor renews another's")
        actions.update_state(lambda st: self.asg.done_typing(st, "q", True, eid=e2))
        _, aid = self.failed_and_stuck()
        actions.update_state(lambda st: self.asg.claim(st, aid, token="old"))
        with late:
            actions.update_state(lambda st: self.asg.recover(st, time.time()))
        actions.update_state(lambda st: self.asg.claim(st, aid, token="new"))
        old = actions.load_state()["assignments"][1]["claim"]
        actions.update_state(lambda st: (self.asg.renew(st, "claim", (aid, "old")), self.asg.release(st, aid, "old"), self.asg.give_back(st, aid, "old")))
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), st["assignments"][1]["claim"]), (None, old))

    def test_a_slow_move_keeps_its_claim(self):
        """ASG-17: a move whose resume takes longer than a lease's time keeps its claim: renewed while it moves, nothing
        recovers it meanwhile."""
        from mycenter.board import asks
        _, aid = self.failed_and_stuck()
        seen = []

        def slow(*a, **kw):
            time.sleep(0.6)
            seen.append(self.asg.recover(actions.load_state(), time.time()))
            return None
        with mock.patch.object(self.asg, "TTL", 0.3), mock.patch.object(asks, "ask_route", side_effect=slow), \
                mock.patch.object(asks, "_items", return_value=[]), self.assertRaises(asks.i18n.UserError):
            asks.assignment_act({"id": aid, "act": "move", "to": "o"})
        self.assertEqual((seen, Q(actions.load_state(), "q")), ([False], ["Wait"]))

    def test_a_typing_outcome_outlives_a_failed_save(self):
        """ASG-18: a typing that failed, whose write then failed in saving: its outcome is kept until written (a try on a
        copy does not spend it), so the next look puts the task back on the queue, not delivered."""
        from mycenter.board import watch
        self.fresh()
        self.hand("q", "Back")
        live = {"q": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "q"}}}
        real = actions.save_state

        def full(st):
            if "typing" in st or "q" not in st.get("pending", {}):
                return real(st)
            raise OSError("disk full")  # the write that settles the typing
        with mock.patch.object(actions, "type_line", return_value="notfound"), mock.patch.object(actions, "save_state", side_effect=full), \
                self.assertRaises(OSError):
            actions.run_pending(live)
        self.assertEqual(len(self.asg.TYPED), 1)
        watch.watch_assignments({})
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), st["assignments"][0]["state"], "typing" in st, self.asg.TYPED), (["Back"], "queued", False, {}))
        self.asg.TYPED.update(live1=True, gone=False)
        self.asg.forget_typed({"typing": {"x": {"entry": {"id": "live1"}}}})
        self.assertEqual(self.asg.TYPED, {"live1": True}, "a typing still in state.json keeps its outcome")
        self.asg.TYPED.clear()

    def test_a_move_recovered_meanwhile_writes_nothing(self):
        """ASG-18: a move whose claim was recovered while it routed (its holder stalled) hands nothing over: the task is
        back where it was, once, and the destination's queue has nothing of it."""
        from mycenter.board import asks
        _, aid = self.failed_and_stuck()

        def stalled(to):
            with mock.patch.object(self.asg.time, "monotonic", return_value=time.monotonic() + self.asg.TTL + 1):
                actions.update_state(lambda st: self.asg.recover(st, time.time()))
            return [{"sid": to, "live": True, "tty": "/dev/ttys5"}]
        with mock.patch.object(asks, "_items", side_effect=stalled), mock.patch.object(asks.actions, "focus"), \
                mock.patch.object(asks.base, "find_live", return_value=None), self.assertRaises(asks.i18n.UserError):
            asks.assignment_act({"id": aid, "act": "move", "to": "o"})
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), Q(st, "o"), [a["sid"] for a in st["assignments"]]), (["Wait"], None, ["f", "q"]))

    def test_two_processes_write_the_state_one_at_a_time(self):
        """ARCH-8, ASG-18: two processes writing state.json at once (a second board, the MCP server) lose none of each other's
        changes."""
        self.fresh()
        actions.update_state(lambda st: st.update(race=0))
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from mycenter.sessions import actions; "
                "[actions.update_state(lambda st: st.update(race=st['race'] + 1)) for _ in range(150)]")
        p = subprocess.Popen([sys.executable, "-c", code, os.path.dirname(os.path.dirname(os.path.abspath(__file__)))], env=os.environ.copy())
        for _ in range(150):
            actions.update_state(lambda st: st.update(race=st["race"] + 1))
        p.wait()
        self.assertEqual(actions.update_state(lambda st: st.pop("race")), 300)

    def outbox_move(self, send, prompt=None):
        """A stuck task moved to a live Codex session "o" whose send does `send`; the board is "stopped" by SystemExit.
        Returns the target's live entry (its log)."""
        from mycenter.board import asks
        from mycenter.agents import textgate
        _, q = self.failed_and_stuck()
        cx = {"agent": "codex", "host": "term", "tty": "/dev/ttys5", "status": "idle", "bg": [],
              "entry": {"id": "o", "cwd": TMP, "last_prompt_ts": "2026-12-29T10:00:00Z", "prompts": []}}
        with mock.patch.object(asks.base, "find_live", side_effect=lambda sid: cx if sid == "o" else None), \
                mock.patch.object(asks.agents.codex, "send", side_effect=lambda sid, texts: send(cx)), \
                mock.patch.object(textgate, "why_not", return_value=None), mock.patch.object(textgate, "mark"), \
                mock.patch.object(asks.agents.codex, "capabilities", return_value={"send"}):
            try:
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
            except SystemExit:
                pass
        return cx, q

    @staticmethod
    def logged(cx, text="Wait"):
        cx["entry"]["prompts"] = [["2026-12-29T10:05:00Z", core.prompt_key(text)]] + cx["entry"]["prompts"]

    def stopped(self):
        """The board that held the outbox's sends was stopped: their leases are a dead process's."""
        gone = self.dead_board()
        actions.update_state(lambda st: [t["lease"].update(gone) for t in (st.get("outbox") or {}).values()])

    def test_a_send_stopped_between_every_two_steps(self):
        """ASG-20: a move to Codex stopped before the send, after the send before its record, or after the record: the
        task ends in one place: recorded where it went (the source let go), or unsure on the target's card after HOLD (ASG-22)."""
        from mycenter.board import watch

        def stop_before(cx):
            raise SystemExit
        cx, q = self.outbox_move(stop_before)
        st = actions.load_state()
        self.assertEqual((len(st["outbox"]), Q(st, "q"), "claim" in st["assignments"][1]), (1, None, True), "written down first")
        self.stopped()
        self.asg.recover(st, time.time())
        watch.watch_assignments({"o": cx})
        st = actions.load_state()
        self.assertEqual((len(st["outbox"]), "claim" in st["assignments"][1]), (1, True), "not recovered: the outbox's, waiting")
        with mock.patch.object(self.asg.time, "time", return_value=time.time() + self.asg.HOLD + self.asg.TTL + 1):
            watch.watch_assignments({"o": cx})
        st = actions.load_state()
        self.assertEqual(("outbox" in st, Q(st, "q"), [(a["sid"], a["state"]) for a in st["assignments"]][1:],
                          [x["text"] for x in st["stranded"]["o"]]), (False, None, [("q", "cancelled"), ("o", "unsure")], ["Wait"]),
                         "not in its log after HOLD: not proven lost (ASG-22): unsure, on the target's card, the source let go")

        def stop_after(cx):
            self.logged(cx)
            raise SystemExit  # sent, then the board stopped before writing it down
        cx, q = self.outbox_move(stop_after)
        self.stopped()
        watch.watch_assignments({"o": cx})
        st = actions.load_state()
        self.assertEqual(("outbox" in st, Q(st, "q"), [(a["sid"], a["state"]) for a in st["assignments"]]),
                         (False, None, [("f", "failed"), ("q", "cancelled"), ("o", "sent")]), "in its log: recorded where it went")
        cx, q = self.outbox_move(lambda cx: self.logged(cx))
        st = actions.load_state()
        self.assertEqual(("outbox" in st, [a["sid"] for a in st["assignments"]]), (False, ["f", "q", "o"]), "recorded: off the outbox")

    def test_a_send_that_fails_or_whose_record_fails(self):
        """ASG-20: a send that raises took nothing: off the outbox, the task back. A send whose record's write fails is
        not given back (it went): the outbox settles it by the log; a holder that comes back after that writes nothing."""
        from mycenter.board import asks, watch

        def broken(cx):
            raise RuntimeError("daemon down")
        with self.assertRaises(RuntimeError):
            self.outbox_move(broken)
        st = actions.load_state()
        self.assertEqual(("outbox" in st, Q(st, "q")), (False, ["Wait"]))
        real = actions.update_state

        def no_record(fn):
            if getattr(fn, "__qualname__", "").startswith("_assigned") and "outbox" in actions.load_state():
                raise OSError("disk full")  # the record of the send
            return real(fn)
        with mock.patch.object(actions, "update_state", side_effect=no_record), self.assertRaises(OSError):
            cx, q = self.outbox_move(lambda cx: self.logged(cx))
        st = actions.load_state()
        self.assertEqual((len(st["outbox"]), Q(st, "q")), (1, None), "not given back: it may have gone")
        cx = {"entry": {"prompts": [["2026-12-29T10:05:00Z", core.prompt_key("Wait")]], "last_prompt_ts": "2026-12-29T10:05:00Z"}}
        with mock.patch.object(self.asg.time, "monotonic", return_value=time.monotonic() + self.asg.TTL + 1):
            watch.watch_assignments({"o": cx})
        st = actions.load_state()
        self.assertEqual(("outbox" in st, Q(st, "q"), [a["sid"] for a in st["assignments"]]), (False, None, ["f", "q", "o"]))
        with self.assertRaises(asks.Lost):  # its holder, late: the record is written already
            actions.update_state(lambda st: (_ for _ in ()).throw(asks.Lost()) if not self.asg.sent_out(st, "gone") else None)

    def test_a_slow_send_is_not_settled_while_it_goes(self):
        """ASG-20: a send slower than a lease's time, its holder alive: its lease is renewed, and nothing settles it
        meanwhile, however long its prompt takes to show."""
        seen = []

        def slow(cx):
            time.sleep(0.6)
            st = actions.load_state()
            seen.append(self.asg.reconcile(st, lambda sid: {}, time.time() + self.asg.HOLD + self.asg.TTL + 1))
            self.logged(cx)
        with mock.patch.object(self.asg, "TTL", 0.3):
            self.outbox_move(slow)
        st = actions.load_state()
        self.assertEqual((seen, "outbox" in st, [a["sid"] for a in st["assignments"]]), ([False], False, ["f", "q", "o"]))

    def test_a_new_send_that_never_arrived_waits_on_the_card(self):
        """ASG-20: a hand-over (no moved task) whose resume the board was stopped in, with no prompt in the session's log
        after HOLD: its assignment is unsure (ASG-22) and its task waits on the session's card (the user sends it again or drops
        it); one whose prompt is there is recorded, sent."""
        from mycenter.board import asks, watch
        for arrived in (False, True):
            self.fresh()
            e = core.Entry(id="z", cwd=TMP)
            agent = mock.Mock(**{"in_app.return_value": False})
            agent.name = "claude"
            agent.launch.side_effect = SystemExit
            with mock.patch.dict(asks.base.INDEX.entries, {"z": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                    mock.patch.object(asks.base, "find_live", return_value=None), self.assertRaises(SystemExit):
                asks.ask_route([{"sid": "z", "live": False}], "Go on", "z", row="row:z")
            self.assertEqual(list(actions.load_state()["outbox"].values())[0]["path"], "resume")
            self.stopped()
            log = {"prompts": [["2999-01-01T00:00:00Z", core.prompt_key("Go on")]]} if arrived else {}
            with mock.patch.object(self.asg.time, "time", return_value=time.time() + self.asg.HOLD + self.asg.TTL + 1):
                watch.watch_assignments({"z": {"status": "busy", "entry": log}})
            st = actions.load_state()
            a = st["assignments"][-1]
            self.assertEqual((a["sid"], a["rows"], a["state"], "outbox" in st), ("z", ["row:z"], "sent" if arrived else "unsure", False))
            self.assertEqual([x["text"] for x in st.get("stranded", {}).get("z", [])], [] if arrived else ["Go on"])
            if not arrived:
                self.assertEqual(self.asg.needs(st, a), "unsure")  # ASG-22: not proven lost: the user decides

    def test_an_unsure_one_settles_however_late_and_wherever(self):
        """ASG-22a (#768): an unsure task is watched as long as it is unsure: its prompt in a closed session's log (the
        index) settles it (done, off the card), so does one that shows up a day later; Send again reads the log once more
        and, the prompt there, sends nothing."""
        from mycenter.board import asks, watch
        for case in ("closed", "a day later", "send again"):
            self.fresh()
            e = core.Entry(id="z", cwd=TMP)
            agent = mock.Mock(**{"in_app.return_value": False})
            agent.name = "claude"
            agent.launch.side_effect = SystemExit
            with mock.patch.dict(asks.base.INDEX.entries, {"z": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                    mock.patch.object(asks.base, "find_live", return_value=None), self.assertRaises(SystemExit):
                asks.ask_route([{"sid": "z", "live": False}], "Go on", "z", row="row:z")
            self.stopped()
            t0 = self.later()
            with mock.patch.object(self.asg.time, "time", return_value=t0):
                watch.watch_assignments({"z": {"status": "idle", "entry": {}}})
            a = actions.load_state()["assignments"][-1]
            self.assertEqual(a["state"], "unsure", case)
            log = {"prompts": [["2999-01-01T00:00:00Z", core.prompt_key("Go on")]]}
            if case == "closed":  # the session closed; its log (the index) has the prompt, and a mark of that turn
                done = core.Entry(id="z", cwd=TMP, **log)
                with mock.patch.dict(watch.base.INDEX.entries, {"z": done}), mock.patch.object(self.asg.time, "time", return_value=t0 + 60), \
                        mock.patch.object(core, "turn_mark", return_value={"mark": "✅", "words": "", "since": "2999-01-01T00:01:00Z"}):
                    watch.watch_assignments({})
                want = ("done", "✅")
            elif case == "a day later":
                with mock.patch.object(self.asg.time, "time", return_value=t0 + 2 * 86400):
                    watch.watch_assignments({"z": {"status": "busy", "entry": log}})
                want = ("working", None)
            else:
                agent.launch.reset_mock()
                with mock.patch.object(asks.base, "find_live", return_value={"entry": log}), self.assertRaises(i18n.UserError) as x:
                    asks.assignment_act({"act": "send", "id": a["id"]})
                self.assertEqual(x.exception.code, "asg_arrived")
                agent.launch.assert_not_called()
                want = ("working", None)
            st = actions.load_state()
            a = next(x for x in st["assignments"] if x["id"] == a["id"])
            self.assertEqual((a["state"], a.get("mark")), want, case)
            self.assertEqual(st.get("stranded", {}).get("z", []), [], case + ": off the card")

    def test_an_unsure_one_let_go_is_watched_no_more(self):
        """ASG-22 (#822): an unsure task sent again is the new hand-over's: the prompt of its text makes the new one
        working, never the old one (one proof, one hand-over); dropped, it is watched no more and ages out."""
        from mycenter import agents
        from mycenter.board import asks, watch
        for act in ("send", "drop"):
            self.fresh()
            e = core.Entry(id="z", cwd=TMP)
            agent = mock.Mock(**{"in_app.return_value": False})
            agent.name = "claude"
            agent.launch.side_effect = SystemExit
            with mock.patch.dict(asks.base.INDEX.entries, {"z": e}), mock.patch.object(asks.base, "agent_of", return_value=agent), \
                    mock.patch.object(asks.base, "find_live", return_value=None), self.assertRaises(SystemExit):
                asks.ask_route([{"sid": "z", "live": False}], "Go on", "z", row="row:z")
            self.stopped()
            t0 = self.later()
            with mock.patch.object(self.asg.time, "time", return_value=t0):
                watch.watch_assignments({"z": {"status": "idle", "entry": {}}})
            old = actions.load_state()["assignments"][-1]["id"]
            cx = {"agent": "codex", "host": "term", "tty": "t", "status": "idle", "entry": {"id": "z", "cwd": TMP}, "bg": []}
            with mock.patch.object(asks.base, "find_live", return_value=cx), mock.patch.object(agents.codex, "send"), \
                    mock.patch.object(asks, "_items", return_value=[{"sid": "z", "live": True, "agent": "codex"}]):
                r = asks.assignment_act({"act": act, "id": old})
            st = actions.load_state()
            by = {x["id"]: x for x in st["assignments"]}
            self.assertEqual(by[old]["state"], "cancelled", act)
            if act == "send":
                new = r["assignment"]["id"]
                log = {"prompts": [["2999-01-01T00:00:00Z", core.prompt_key("Go on")]]}
                watch.watch_assignments({"z": {"status": "busy", "agent": "codex", "entry": log}})
                by = {x["id"]: x for x in actions.load_state()["assignments"]}
                self.assertEqual((by[old]["state"], by[new]["state"]), ("cancelled", "working"))
            else:
                self.assertEqual(r["result"], "dropped")
                self.asg.make(st, "z", "claude", "tab", "Other", now=time.time() + 40 * 86400)
                self.assertNotIn(old, [x["id"] for x in st["assignments"]], "aged out")

    def later(self):
        return time.time() + self.asg.HOLD + self.asg.TTL + 1

    def test_one_logged_prompt_settles_one_transfer(self):
        """ASG-22: two unheld sends of one text to one session and one prompt of it in the log: one is sent (it takes
        the prompt), the other unsure; a closed target's log is read from the index."""
        from mycenter.board import watch
        gone = self.dead_board()
        for closed in (False, True):
            self.fresh()

            def two(st):
                for _ in range(2):
                    tid = self.asg.outbox(st, "o", "Wait", "codex", "codex", {"prompt0": "2026-12-29T10:00:00Z"})
                    st["outbox"][tid]["lease"].update(gone)
            actions.update_state(two)
            log = {"prompts": [["2026-12-29T10:05:00Z", core.prompt_key("Wait")]]}
            e = core.Entry(id="o", cwd=TMP, **log)
            with mock.patch.dict(watch.base.INDEX.entries, {"o": e} if closed else {}), \
                    mock.patch.object(self.asg.time, "time", return_value=self.later()):
                watch.watch_assignments({} if closed else {"o": {"status": "idle", "entry": log}})
            st = actions.load_state()
            self.assertEqual((sorted(a["state"] for a in st["assignments"]), "outbox" in st), (["sent", "unsure"], False), closed)

    def test_a_send_is_settled_by_its_last_renewal(self):
        """ASG-22: a send renewed until a moment ago (a busy Codex queue, a slow answer) and then left: HOLD counts from
        its last renewal, not from when it was written down."""
        self.fresh()
        gone, now = self.dead_board(), time.time()

        def old(st):
            tid = self.asg.outbox(st, "o", "Wait", "codex", "codex", {}, now=now - 3 * self.asg.HOLD)
            st["outbox"][tid]["lease"].update(gone, until=now - 10)
        actions.update_state(old)
        self.assertFalse(actions.update_state(lambda st: self.asg.reconcile(st, lambda sid: {}, now)))
        self.assertTrue(actions.update_state(lambda st: self.asg.reconcile(st, lambda sid: {}, now + self.asg.HOLD)))

    def test_a_recovered_move_and_a_command_send_nothing_through_the_outbox(self):
        """ASG-22: a move whose task was recovered before its send sends nothing (Lost, before the send); a command is
        no task: it goes without an outbox or an assignment."""
        from mycenter.board import asks
        _, q = self.failed_and_stuck()
        aid = actions.update_state(lambda st: next(a["id"] for a in st["assignments"] if a["sid"] == "q"))
        self.assertTrue(actions.update_state(lambda st: self.asg.claim(st, aid, token="t1")))
        actions.update_state(lambda st: self.asg.give_back(st, aid, "t1"))
        deliver = mock.Mock()
        with self.assertRaises(asks.Lost):
            asks._out("o", "Wait", "codex", "codex", {"claim": {"aid": aid, "token": "t1"}}, deliver)
        deliver.assert_not_called()
        self.assertNotIn("outbox", actions.load_state())
        asks._out("o", "/compact", "codex", "codex", {}, deliver)
        deliver.assert_called_once()
        self.assertNotIn("outbox", actions.load_state())

    def test_a_send_that_may_have_gone(self):
        """ASG-22: a send that may have gone (Codex took longer than its answer's time) is neither given back nor
        written off: it stays on the outbox; with no prompt after HOLD it is unsure on the target's card, and once its
        prompt shows it is working and off the card. The user may send it again from there."""
        from mycenter.board import watch
        from mycenter import agents

        def unsure(cx):
            raise agents.base.Unsure("codex_unsure")
        with self.assertRaises(agents.base.Unsure):
            self.outbox_move(unsure)
        st = actions.load_state()
        self.assertEqual((len(st["outbox"]), Q(st, "q")), (1, None), "may have gone: kept, not back at its source")
        self.stopped()
        with mock.patch.object(self.asg.time, "time", return_value=self.later()):
            watch.watch_assignments({"o": {"status": "idle", "entry": {"prompts": []}}})
        st = actions.load_state()
        a = st["assignments"][-1]
        self.assertEqual((a["sid"], a["state"], self.asg.needs(st, a), [x["text"] for x in st["stranded"]["o"]]),
                         ("o", "unsure", "unsure", ["Wait"]))
        probe = copy.deepcopy(st)
        self.assertEqual(self.asg.claim(probe, a["id"], token="t"), "Wait", "Your turn's Send again takes it")
        log = {"prompts": [["2999-01-01T00:00:00Z", core.prompt_key("Wait")]]}
        watch.watch_assignments({"o": {"status": "busy", "entry": log}})
        st = actions.load_state()
        self.assertEqual((st["assignments"][-1]["state"], "stranded" in st and "o" in st["stranded"]), ("working", False),
                         "it arrived after all")

    def test_two_board_processes(self):
        """ASG-17: a claim made by another board process is not taken from it while that process runs (and renews it);
        once that process is gone (the board restarted), it is given back at once."""
        _, aid = self.failed_and_stuck()
        code = ("import sys,time; sys.path.insert(0, sys.argv[1]); from mycenter.sessions import actions, assignments as g; "
                "actions.update_state(lambda st: g.claim(st, sys.argv[2], token='other')); print('held', flush=True); time.sleep(60)")
        p = subprocess.Popen([sys.executable, "-c", code, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), aid],
                             stdout=subprocess.PIPE, text=True, env=os.environ.copy())
        try:
            self.assertEqual(p.stdout.readline().strip(), "held")
            st = actions.load_state()
            self.assertEqual((Q(st, "q"), st["assignments"][1]["claim"]["lease"]["pid"]), (None, p.pid))
            self.assertFalse(actions.update_state(lambda st: self.asg.recover(st, time.time())), "its process runs")
        finally:
            p.kill()
            p.wait()
            p.stdout.close()
        self.assertTrue(actions.update_state(lambda st: self.asg.recover(st, time.time())), "its process gone")
        self.assertEqual(Q(actions.load_state(), "q"), ["Wait"])

    def test_a_failed_typing_write_is_recovered(self):
        """ASG-15: a typing whose outcome could not be written is not owned for ever: the next look settles it as it
        went (typed, or back on the queue), and the session takes tasks again."""
        _, q = self.failed_and_stuck()
        live = {"q": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "q"}}}
        real = actions.update_state

        def broken(fn):  # the write after typing fails (a full disk, a lock)
            if getattr(fn, "__qualname__", "").startswith("run_pending") and "typing" in actions.load_state():
                raise OSError("disk full")
            return real(fn)
        for ok, after, known in (("notfound", (["Wait"], "queued"), True), ("notfound", (None, "delivered"), False)):
            with mock.patch.object(actions, "type_line", return_value=ok), mock.patch.object(actions, "update_state", side_effect=broken), \
                    self.assertRaises(OSError):
                actions.run_pending(live)
            st = actions.load_state()
            self.assertEqual(self.asg.TYPED, {st["typing"]["q"]["entry"]["id"]: ok == "ok"})
            if known:
                self.assertTrue(self.asg.recover(st, time.time()), "at once: how it went is known")
            else:  # ASG-17: nothing known of how it went (the board restarted): once its lease runs out, taken as typed
                self.asg.TYPED.clear()
                self.assertFalse(self.asg.recover(st, time.time()))
                with mock.patch.object(self.asg.time, "monotonic", return_value=time.monotonic() + self.asg.TTL + 1):
                    self.assertTrue(self.asg.recover(st, time.time()))
            self.assertEqual((Q(st, "q"), st["assignments"][1]["state"], "typing" in st), (*after, False))
            actions.update_state(lambda s: s.update(pending=st["pending"], assignments=st["assignments"], typing={}) or s.pop("typing"))

    def test_close_all_waits_for_a_task_just_typed(self):
        """ASG-15, ASG-19: Close all does not close a session a task was typed into while its log does not show the
        task's prompt yet (the look still says idle): it closes once the prompt shows; it gives up waiting once the log
        has a newer prompt that is not it, or after HOLD. A task queued for a session while an earlier one closes keeps
        it open (read for each session just before closing it)."""
        from mycenter.board import power
        key = core.prompt_key

        def tick(entry, closing=("z",), now=None, close=None):
            actions.update_state(lambda st: st.update(power_off={"closing": list(closing)}))
            s = {"tty": "/dev/ttys4", "status": "idle", "entry": {"id": "z", **entry}, "bg": []}
            with mock.patch.object(power, "_close", side_effect=close or (lambda x: "ok")) as c, \
                    mock.patch.object(power.assignments.time, "time", return_value=now or time.time()):
                power.power_tick({sid: {**s, "entry": {**s["entry"], "id": sid}} for sid in closing})
            actions.update_state(lambda st: st.pop("power_off", None))
            return [x.args[0]["entry"]["id"] for x in c.call_args_list]
        for later, closed in (({}, []), ({"prompts": [["2999-01-01T00:00:00Z", key("Go")]]}, ["z"]),
                              ({"prompts": [["2999-01-01T00:00:00Z", key("something else")]]}, ["z"])):
            self.fresh()
            self.hand("z", "Go")
            with mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep"):
                actions.run_pending({"z": {"tty": "/dev/ttys4", "status": "idle", "entry": {"id": "z"}}})
            self.assertEqual(tick({}), [], "typed, its prompt not in the log yet")
            self.assertEqual(tick(later), closed, later)
        self.assertEqual(tick({}, now=time.time() + self.asg.HOLD + self.asg.TTL + 1), ["z"], "given up after HOLD")
        self.fresh()  # ASG-22: the same text twice, one prompt in the log: it is the first's; the second still holds
        for _ in range(2):
            self.hand("z", "Go")
            with mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep"):
                actions.run_pending({"z": {"tty": "/dev/ttys4", "status": "idle", "entry": {"id": "z"}}})
        one = {"prompts": [["2999-01-01T00:00:00Z", key("Go")]]}
        self.assertEqual(tick(one), [], "one prompt for two tasks")
        self.assertEqual(tick({"prompts": one["prompts"] + [["2999-01-01T00:00:01Z", key("Go")]]}), ["z"], "both shown")
        st = actions.load_state()  # the first already working on that prompt: the second is still not seen
        p = self.asg._ts("2999-01-01T00:00:00Z")
        st["assignments"][0].update(state="working", prompt_at=p)
        self.assertTrue(self.asg.unseen(st, "z", one, time.time()), "a prompt another assignment took is not this one's")
        self.fresh()
        self.assertEqual(tick({}, closing=("a", "z"), close=lambda x: (x["entry"]["id"] == "a" and self.hand("z", "Late")) or "ok"), ["a"])

    def test_the_same_task_handed_while_it_is_typed(self):
        """ASG-15, ASG-16: the same text handed to the session again while it is typed is a second assignment with its own
        queue entry: the typed one is settled alone; a failed typing puts its own entry back: two tasks queued."""
        from mycenter.board import asks
        live = {"t": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "t"}}}
        for ok in ("ok", "notfound"):
            self.fresh()
            with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
                hand = lambda row: asks.ask_route([{"sid": "t", "live": True, "tty": "/dev/ttys6"}], "Do", "t", row=row)
                hand("r1")

                def typing(tty, text):
                    hand("r2")
                    return ok
                with mock.patch.object(actions, "type_line", side_effect=typing), mock.patch.object(actions.time, "sleep"):
                    actions.run_pending(live)
            st = actions.load_state()
            self.assertEqual([(a["rows"], a["state"]) for a in st["assignments"]],
                             [(["r1"], "delivered" if ok == "ok" else "queued"), (["r2"], "queued")], ok)
            self.assertEqual(Q(st, "t"), ["Do"] if ok == "ok" else ["Do", "Do"], ok)
            self.assertEqual([x.get("asg") for x in st["pending"]["t"]], [a["id"] for a in st["assignments"] if a["state"] == "queued"])

    def test_a_slow_send_keeps_its_own_prompt(self):
        """ASG-15: sent straight (Codex's queue), the task's own prompt logged while the send still waited for its answer
        is its own: the time it was sent from is when the send started."""
        st, T = {}, 10_000_000
        a = self.asg.make(st, "c", "codex", "codex", "Do", "r", now=T + 20, prompt0=T - 100)
        self.asg.advance(st, {"c": self.S("busy", T + 2, said="Do")}, now=T + 21)
        self.assertEqual(a["state"], "working", "ASG-19: known by its text, whenever the send's answer came")
        self.assertNotIn("t0", a)

    def test_a_queue_from_before_entries_is_read_the_same_every_time(self):
        """ASG-16: a state.json from before queue entries (bare strings): each load reads the same entries, with the same
        ids, the task bound to its assignment once; a typing and a claim holding a bare string are read as entries; the
        old task is then typed and settled."""
        self.fresh()
        T = time.time()
        raw = {"pending": {"q": ["Wait", "/color red", "Wait"], "r": ["Old"]},
               "assignments": [{"id": "a1", "sid": "q", "agent": "claude", "path": "tab", "text": self.asg.digest("Wait"), "rows": ["x"],
                                "at": T, "state": "queued", "history": [["queued", T]]},
                               {"id": "a2", "sid": "r", "agent": "claude", "path": "tab", "text": self.asg.digest("Moved"), "rows": [],
                                "at": T - 3600, "state": "queued", "history": [["queued", T - 3600]],
                                "claim": {"item": "Moved", "where": "pending", "i": 0, "prev": None, "next": "Old", "at": T, "token": None}}],
               "typing": {"z": {"text": "Typed", "at": T}}}
        with open(actions.STATE_PATH, "w") as f:
            json.dump(raw, f)
        one, two = actions.load_state(), actions.load_state()
        self.assertEqual(one["pending"], two["pending"], "the same ids at every load")
        self.assertEqual([(x["text"], x.get("asg")) for x in one["pending"]["q"]], [("Wait", "a1"), ("/color red", None), ("Wait", None)])
        self.assertEqual((one["typing"]["z"]["entry"]["text"], one["assignments"][1]["claim"]["item"]["asg"]), ("Typed", "a2"))
        self.asg.give_back(one, "a2")
        self.assertEqual(Q(one, "r"), ["Moved", "Old"], "a neighbour from before found again by its text")
        with open(actions.STATE_PATH, "w") as f:
            json.dump({"pending": {"q": ["Wait"]}, "assignments": raw["assignments"][:1]}, f)
        with mock.patch.object(actions, "type_line", return_value="ok"), mock.patch.object(actions.time, "sleep"):
            actions.run_pending({"q": {"tty": "/dev/ttys6", "status": "idle", "entry": {"id": "q"}}})
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), st["assignments"][0]["state"]), (None, "delivered"))

    def test_the_same_task_handed_again_while_it_moves(self):
        """ASG-16 (ASG-12/14's limit gone): the same text handed again to a session while its stuck one is moved away is
        a task of its own: a move that fails gives back only the moved one, and one that goes clears only the moved one."""
        from mycenter.board import asks
        real = asks.ask_route
        for fails in (True, False):
            _, q = self.failed_and_stuck()

            def route(*a, **kw):  # the user hands "Wait" to the same session again while the move is under way
                with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
                    real([{"sid": "q", "live": True, "tty": "/dev/ttys6"}], "Wait", "q", row="again")
                if fails:
                    raise asks.i18n.UserError("not_live")
                actions.update_state(kw["then"])
                return {"result": "queued", "sid": "o"}
            with mock.patch.object(asks, "ask_route", side_effect=route), self.assertRaises(asks.i18n.UserError) if fails else contextlib.nullcontext():
                asks.assignment_act({"id": q, "act": "move", "to": "o"})
            st = actions.load_state()
            mine = [(a["rows"], a["state"]) for a in st["assignments"] if a["sid"] == "q"]
            if fails:
                self.assertEqual((Q(st, "q"), mine), (["Wait", "Wait"], [(["rq"], "queued"), (["again"], "queued")]))
            else:
                self.assertEqual((Q(st, "q"), mine), (["Wait"], [(["rq"], "cancelled"), (["again"], "queued")]))

    def test_a_hand_over_beside_a_bare_text_has_its_own_entry(self):
        """ASG-16: the queue never decides that a hand-over is a text already queued: beside the same text with no
        assignment, the new task gets an entry of its own; the page gets every text, in order."""
        from mycenter.board import asks
        self.fresh()
        actions.queue_commands("s", ["Do", "/color red"])
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": "s", "live": True, "tty": "/dev/ttys6"}], "Do", "s", row="r")
        st = actions.load_state()
        self.assertEqual(self.asg.queued(st, "s"), ["Do", "/color red", "Do"])
        self.assertEqual([x.get("asg") for x in st["pending"]["s"]], [None, None, st["assignments"][0]["id"]])

    def test_a_state_from_before_with_two_tasks_for_one_string(self):
        """ASG-16 (H1 review): before ASG-16 a failed typing beside a hand-over of the same text left one string for two
        queued assignments, and a typing from before ASG-15 named no assignment: read now, each queued assignment has a
        place of its own, and a typing recovered settles its own."""
        T = time.time()
        mk = lambda i, sid="q", t="Do": {"id": i, "sid": sid, "agent": "claude", "path": "tab", "text": self.asg.digest(t), "rows": [i],
                                         "at": T, "state": "queued", "history": [["queued", T]]}
        old = {"pending": {"q": ["Do"]}, "assignments": [mk("a1"), mk("a2"), mk("a4"), mk("a3", "z", "Typed")],
               "typing": {"z": {"text": "Typed", "at": T - 3600}}, "stranded": {"y": [{"text": "X", "at": 1}, {"text": "X", "at": 2}]}}
        st = self.asg.normalize(json.loads(json.dumps(old)))
        self.assertEqual(invariant(st), [])
        self.assertEqual(sorted(x["asg"] for x in st["pending"]["q"]), ["a1", "a2", "a4"])
        self.assertEqual(self.asg.normalize(json.loads(json.dumps(old)))["stranded"], st["stranded"], "a card's ids the same at every load")
        self.assertEqual((st["typing"]["z"]["asg"], st["typing"]["z"]["entry"]["asg"]), ("a3", "a3"))
        self.assertEqual(self.asg.normalize(json.loads(json.dumps(old)))["pending"], st["pending"], "the same entries at every load")
        self.asg.recover(st, T)
        self.assertEqual(([a["state"] for a in st["assignments"]], invariant(st)), (["queued", "queued", "queued", "delivered"], []))

    def test_a_card_task_is_picked_by_its_id(self):
        """ASG-16 (H1 review): two tasks of the same text on a card (two failures, or one from before assignments beside
        one): sent or dropped, only the one picked goes; the other and its assignment stay."""
        from mycenter.board import asks
        for first in ("asg", "bare"):
            self.fresh()
            for row in ("r1", "r2"):  # handed, the session gone, handed again, gone again
                with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
                    asks.ask_route([{"sid": "f", "live": True, "tty": "/dev/ttys7"}], "Lost", "f", row=row)
                if first == "bare" and row == "r1":  # a task from before assignments
                    actions.update_state(lambda st: (st["pending"]["f"][0].pop("asg"), st["assignments"].pop()))
                actions._gone["f"] = time.time() - 60
                actions.strand_gone({})
            card = actions.stranded("f")
            self.assertEqual([x["text"] for x in card], ["Lost", "Lost"], first)
            pick, keep = (card[1], card[0]) if first == "asg" else (card[0], card[1])  # the bare one: dropped off the card itself
            asks.stranded({"sid": "f", "id": pick["id"], "text": "Lost", "act": "drop"})
            self.assertEqual([x["id"] for x in actions.stranded("f")], [keep["id"]], first)
            st = actions.load_state()
            a = next(a for a in st["assignments"] if a["id"] == keep.get("asg", st["assignments"][0]["id"]))
            self.assertEqual(self.asg.needs(st, a), "failed", "the one not picked still waits on its card")

    def test_only_the_model_touches_the_queue(self):
        """ARCH-8, ASG-16 (#717): the board's queue (state's "pending") is read and changed only by the model (assignments.py,
        actions.py); the rest asks it (queued, take_queue, pending), so no one reads an entry as a bare string."""
        import re as _re
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mycenter")
        raw = _re.compile(r'\["pending"\]|\.(?:get|pop|setdefault)\("pending"')
        bad = []
        for d, _, fs in os.walk(root):
            for f in fs:
                p = os.path.join(d, f)
                rel = os.path.relpath(p, root).replace(os.sep, "/")
                if f.endswith(".py") and rel not in ("sessions/assignments.py", "sessions/actions.py", "board/demo.py"):  # demo: its scenario's own key
                    bad += [f"{rel}:{i}" for i, line in enumerate(open(p, encoding="utf-8"), 1) if raw.search(line)]
        self.assertEqual(bad, [])

    def test_a_claim_outlives_a_stopped_board(self):
        """ASG-13: a claimed task is kept on its assignment in state.json: claimed once; a board stopped before it went on
        gives it back after CLAIM_AGE; a text the board stopped typing is taken as typed."""
        T = 10_000_000
        st = {"pending": {"q": ["A", "Wait", "B"]}}
        a = self.asg.make(st, "q", "claude", "tab", "Wait", None, now=T - 3600)
        self.assertEqual(self.asg.claim(st, a["id"], now=T), "Wait")
        self.assertIsNone(self.asg.claim(st, a["id"], now=T), "claimed once")
        st["pending"]["q"].append("Wait")  # the same task queued again meanwhile: a new one, not the claimed one
        c = self.asg.make(st, "q", "claude", "tab", "Wait", None, now=T - 3600)
        self.assertIsNot(c, a)
        self.assertIsNone(self.asg.claim(st, a["id"], now=T), "claimed once, though its text is queued again")
        st["pending"]["q"].remove("Wait")
        self.assertEqual((Q(st, "q"), json.loads(json.dumps(st))["assignments"][0]["claim"]["item"]["text"]), (["A", "B"], "Wait"))
        self.assertFalse(self.asg.recover(st, now=T + 10))
        gone = self.dead_board()
        a["claim"]["lease"].update(gone)  # ASG-17: the board that claimed it was stopped: given back at once
        self.assertTrue(self.asg.recover(st, now=T + 10))
        self.assertEqual((Q(st, "q"), "claim" in a), (["A", "Wait", "B"], False))
        b = self.asg.make(st, "t", "claude", "tab", "Go", None, now=T)
        st["pending"]["t"] = ["Go"]
        self.assertTrue(self.asg.reserve(st, "t", "Go", now=T))
        self.assertFalse(self.asg.reserve(st, "t", "Go", now=T), "taken once")
        self.assertFalse(self.asg.recover(st, now=T + 10))
        st["typing"]["t"]["lease"].update(gone)
        self.assertTrue(self.asg.recover(st, now=T + 10))
        self.assertEqual((b["state"], "typing" in st, "t" in st["pending"]), ("delivered", False, False))

    def test_a_claimed_task_is_not_stranded(self):
        """ASG-13: a task claimed while its session goes away is not put on the card again (the queue is read again)."""
        _, q = self.failed_and_stuck()
        actions.update_state(lambda st: self.asg.claim(st, q))
        actions._gone["q"] = time.time() - 60
        actions.update_state(lambda st: st["pending"].setdefault("q", []).append(self.asg.entry("Wait")))
        real = actions.update_state

        def claim_first(fn):  # claimed between strand_gone's read and its write
            real(lambda st: st["pending"].update(q=[x for x in st["pending"]["q"] if x["text"] != "Wait"]))
            return real(fn)
        with mock.patch.object(actions, "update_state", side_effect=claim_first):
            actions.strand_gone({})
        self.assertEqual([x["text"] for x in actions.stranded("q")], [])

    def test_the_routing_decides_the_paste(self):
        """ASG-13: whether a task can only be copied is decided by the routing, not before it: an app session that turns
        busy (its Stop hook will take it) gets a stuck task queued; one idle refuses it, the task back in its queue."""
        from mycenter.board import asks
        _, q = self.failed_and_stuck()
        app = {"agent": "claude", "host": "app", "tty": None, "status": "idle", "entry": {"id": "o", "cwd": TMP}, "bg": [], "app_id": "x"}
        with mock.patch.object(asks.base, "find_live", side_effect=lambda sid: app if sid == "o" else None), \
                mock.patch.dict(asks.base.INDEX.entries, {"o": core.Entry(id="o", cwd=TMP)}), \
                mock.patch.dict(asks._stop_hook, {"o": 1}, clear=False):
            real = asks.queue_for_app

            def turns_busy(*a, **k):
                app["status"] = "busy"
                return real(*a, **k)
            with mock.patch.object(asks, "queue_for_app", side_effect=turns_busy), mock.patch.object(asks.agents.claude, "send"):
                self.assertEqual(asks.assignment_act({"id": q, "act": "move", "to": "o"})["result"], "queued_app")
        st = actions.load_state()
        self.assertEqual(("q" in st.get("pending", {}), st["assignments"][1]["state"], "claim" in st["assignments"][1]), (False, "cancelled", False))

    def test_an_old_failure_is_not_the_new_one(self):
        """ASG-10: the same text failing again: the card's entry is the new failure's; the old one needs nothing and its
        buttons refuse."""
        from mycenter.board import asks
        f, _ = self.failed_and_stuck()
        asks.assignment_act({"id": f, "act": "drop"})
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            asks.ask_route([{"sid": "f", "live": True, "tty": "/dev/ttys7"}], "Lost", "f", row="rf2")
        actions._gone["f"] = time.time() - 60
        actions.strand_gone({})
        st = actions.load_state()
        new = st["assignments"][-1]["id"]
        self.assertEqual([(x["id"], self.asg.needs(st, x)) for x in st["assignments"] if x["sid"] == "f"], [(f, None), (new, "failed")])
        with self.assertRaises(asks.i18n.UserError):
            asks.assignment_act({"id": f, "act": "drop"})
        self.assertEqual([x["text"] for x in actions.stranded("f")], ["Lost"], "the new one's task is untouched")

    def test_a_route_that_fails_gives_it_back(self):
        """ASG-10: the task went nowhere (an error on the way): it is back where it was, in its place."""
        from mycenter.board import asks
        f, q = self.failed_and_stuck()
        actions.queue_commands("q", ["After"])
        a, b, c = self.to_o()
        with a, b, c, mock.patch.object(asks, "ask_route", side_effect=RuntimeError("down")):
            for x in (f, q):
                with self.assertRaises(RuntimeError):
                    asks.assignment_act({"id": x, "act": "move", "to": "o"})
        st = actions.load_state()
        self.assertEqual((Q(st, "q"), [x["text"] for x in actions.stranded("f")]), (["Wait", "After"], ["Lost"]))
        self.assertEqual([self.asg.needs(st, x) for x in st["assignments"]], ["failed", "stuck"])

    def test_to_a_codex_session(self):
        """ASG-10: "Another session…" can pick a live Codex thread, which Claude's index does not have."""
        from mycenter.board import asks
        from mycenter import agents
        f, _ = self.failed_and_stuck(about=None)
        cx = {"agent": "codex", "host": "term", "tty": None, "status": "idle", "entry": {"id": "cx1", "cwd": TMP}, "bg": []}
        with mock.patch.object(asks.base, "find_live", side_effect=lambda sid: cx if sid == "cx1" else None), \
                mock.patch.object(agents.codex, "send") as send, mock.patch.object(asks.base, "agent_of", return_value=agents.codex):
            r = asks.assignment_act({"id": f, "act": "move", "to": "cx1"})
        self.assertEqual((r["result"], r["assignment"]["path"], r["assignment"]["rows"]), ("queued", "codex", ["rf"]))
        send.assert_called_once_with("cx1", ["Lost"])
        self.assertEqual(actions.stranded("f"), [])

    def test_a_command_is_no_assignment(self):
        """ASG-10: a slash command typed to a session (a reply "/compact") is a command, not a task: no assignment."""
        from mycenter.board import asks
        self.fresh()
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=None):
            r = asks.ask_route([{"sid": "c", "live": True, "tty": "/dev/ttys4"}], "/compact", "c")
        self.assertEqual((r["result"], "assignment" in r, self.mine()), ("queued", False, []))

    @staticmethod
    def S(status, prompt=None, mark=None, since=None, said="A", before=()):
        """A session as the board sees it: its last prompt at `prompt` with the text `said` (ASG-19: known by its key),
        after the prompts `before` [(ts, text)]."""
        from datetime import datetime, timezone
        iso = lambda t: datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")
        prompts = [[iso(t), core.prompt_key(x)] for t, x in ([(prompt, said)] if prompt else []) + list(reversed(before))]
        return {"status": status, "entry": {"last_prompt_ts": prompt and iso(prompt), "prompts": prompts,
                                            "turn_mark": mark and {"mark": mark, "since": iso(since)}}}

    def working(self, T, sid="w"):
        st = {}
        a = self.asg.make(st, sid, "claude", "tab", "A", "r", now=T)
        self.asg.settle(st, sid, ["A"], "typed", now=T)
        self.asg.advance(st, {sid: self.S("busy", T + 1)}, now=T + 2)
        self.assertEqual(a["state"], "working")
        return st, a

    def test_quiet_is_continuous(self):
        """ASG-11: a busy moment starts the quiet again; waiting for an approval is not quiet; a long turn's first quiet
        sample is not the end of it."""
        T, Q = 10_000_000, self.asg.QUIET
        st, a = self.working(T)
        S = self.S
        self.asg.advance(st, {"w": S("busy", T + 1)}, now=T + 300)  # five minutes of work
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 301)
        self.assertEqual(a["state"], "working", "one quiet sample after a long turn is not its end")
        self.asg.advance(st, {"w": S("busy", T + 1)}, now=T + 310)
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 315)
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 315 + Q - 1)
        self.assertEqual(a["state"], "working", "the busy moment started the quiet again")
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 315 + Q)
        self.assertEqual((a["state"], a["mark"]), ("done", None))
        st, b = self.working(T, "p")
        for t in range(10, 200, 10):
            self.asg.advance(st, {"p": S("waiting", T + 1)}, now=T + t)
        self.assertEqual(b["state"], "working", "waiting for an approval is not the turn's end")

    def test_quiet_then_an_approval(self):
        """ASG-12: a quiet moment then an approval waited for: the approval starts the quiet again, and the turn is not
        done while it waits, however long."""
        T, Q, S = 10_000_000, self.asg.QUIET, self.S
        st, a = self.working(T)
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 10)
        for t in range(11, 11 + 3 * Q):
            self.asg.advance(st, {"w": S("waiting", T + 1)}, now=T + t)
        self.assertEqual(a["state"], "working")
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 12 + 3 * Q)
        self.assertEqual(a["state"], "working", "the quiet starts after the approval")
        self.asg.advance(st, {"w": S("idle", T + 1)}, now=T + 12 + 4 * Q)
        self.assertEqual(a["state"], "done")

    def test_the_limits_spare_what_is_watched(self):
        """ASG-12: a task just sent, not yet confirmed, is kept past the limits; settled history goes by when it
        settled, not by when it was made."""
        T = 10_000_000
        st = {}
        old = self.asg.make(st, "o", "claude", "tab", "Old", None, now=T - 40 * 86400)
        self.asg.settle(st, "o", ["Old"], "typed", now=T - 60)  # made long ago, typed in a minute ago
        for i in range(self.asg.KEEP + 5):
            self.asg.make(st, f"q{i}", "claude", "tab", "T", None, now=T)
        new = self.asg.make(st, "cx", "codex", "codex", "New", None, now=T)
        ids = [x["id"] for x in st["assignments"]]
        self.assertIn(new["id"], ids, "the one just sent")
        self.assertIn(old["id"], ids, "watched: typed in a minute ago")
        st = {}
        old = self.asg.make(st, "o", "claude", "tab", "Old", None, now=T - 40 * 86400)
        self.asg.settle(st, "o", ["Old"], "cleared", now=T - 60)
        self.asg.make(st, "x", "claude", "tab", "X", None, now=T)
        self.assertIn(old["id"], [x["id"] for x in st["assignments"]], "settled a minute ago: within 30 days")

    def test_the_same_text_from_two_sources(self):
        """ASG-12: the same text queued from a source with no rule and from one with a rule is one assignment that
        keeps both; a move asks each one's rule."""
        from mycenter.board import asks
        from mycenter.agents import textgate
        T = 10_000_000
        st = {}
        a = self.asg.make(st, "s", "claude", "tab", "Do", None, now=T)
        self.assertIs(self.asg.make(st, "s", "claude", "tab", "Do", "r2", now=T + 5, src="mail"), a)
        self.assertEqual((self.asg.srcs_of(a), a["handed"]), (["mail"], {"r2": T + 5}))
        self.asg.make(st, "s", "claude", "tab", "Do", None, now=T + 6, src="teams")
        self.assertEqual(self.asg.srcs_of(a), ["mail", "teams"])
        a["src"], seen = ["mail", "teams"], []
        with mock.patch.object(textgate, "why_not", side_effect=lambda ag, s: seen.append(s) or (("no", {}) if s == "teams" else None)):
            self.fresh()
            actions.update_state(lambda s: s.update(assignments=[dict(a, state="queued", at=T - 9999)], pending={"s": ["Do"]}))
            p1, p2, p3 = self.to_o()
            with p1, p2, p3, self.assertRaises(asks.i18n.UserError):
                asks.assignment_act({"id": a["id"], "act": "move", "to": "o"})
        self.assertIn("teams", seen)
        self.assertEqual(actions.pending(), {"s": ["Do"]}, "refused: given back as it was")

    def test_given_back_after_its_neighbour(self):
        """ASG-12: a task given back goes after the entry that was before it, though the queue changed meanwhile."""
        st = {"pending": {"s": ["A", "B", "C"]}, "assignments": []}
        b = self.asg.make(st, "s", "claude", "tab", "B", None, now=1)
        b["at"] = 0
        st["assignments"][0]["history"] = [["queued", 0]]
        self.assertEqual(self.asg.claim(st, b["id"]), "B")
        self.assertEqual(Q(st, "s"), ["A", "C"])
        q = st["pending"]["s"]
        drop = lambda t: q.remove(next(x for x in q if x["text"] == t))
        drop("A")
        q.insert(0, self.asg.entry("Z"))
        self.asg.give_back(st, b["id"])
        self.assertEqual(Q(st, "s"), ["Z", "B", "C"], "A is gone: still before C")
        self.assertEqual(self.asg.claim(st, b["id"]), "B")
        drop("C")
        q.insert(0, self.asg.entry("Y"))
        self.asg.give_back(st, b["id"])
        self.assertEqual(Q(st, "s"), ["Y", "Z", "B"], "C is gone: after Z")
        q[:] = [self.asg.entry(t, b["id"] if t == "B" else None) for t in "ABC"]
        self.assertEqual(self.asg.claim(st, b["id"]), "B")
        drop("A")
        self.asg.give_back(st, b["id"])
        self.assertEqual(Q(st, "s"), ["B", "C"], "not after C (its old index)")

    def test_only_a_newer_prompt_is_its_own(self):
        """ASG-11: a task given to Codex's queue 2 s into its current turn: that turn's prompt is not the task's; a newer
        one is, and two tasks waiting do not both take one prompt (the older takes it)."""
        T = 10_000_000
        st, S = {}, self.S
        a = self.asg.make(st, "cx", "codex", "codex", "A", "r1", now=T + 2, prompt0=T)
        b = self.asg.make(st, "cx", "codex", "codex", "B", "r2", now=T + 3, prompt0=T)
        self.asg.advance(st, {"cx": S("busy", T, said="A")}, now=T + 4)
        self.assertEqual((a["state"], b["state"]), ("sent", "sent"), "the turn before, though of the same text")
        self.asg.advance(st, {"cx": S("idle", T, "✅", T + 10, said="A")}, now=T + 11)
        self.assertEqual((a["state"], b["state"]), ("sent", "sent"), "the earlier turn's mark ends nothing of theirs")
        self.asg.advance(st, {"cx": S("busy", T + 15, said="mine", before=[(T, "A")])}, now=T + 16)
        self.assertEqual((a["state"], b["state"]), ("sent", "sent"), "ASG-19: the user's own prompt after the hand-over is not theirs")
        both = [(T, "A"), (T + 15, "mine"), (T + 20, "A")]  # ASG-19: two prompts between two looks: each its own
        self.asg.advance(st, {"cx": S("busy", T + 40, said="B", before=both)}, now=T + 41)
        self.assertEqual((a["state"], b["state"], a["prompt_at"], b["prompt_at"]), ("working", "working", T + 20, T + 40))

    def test_the_hand_over_knows_the_last_prompt(self):
        """ASG-11: ask_route keeps the session's last prompt at the hand-over as the assignment's prompt0."""
        from mycenter.board import asks
        self.fresh()
        live = {"agent": "claude", "host": "term", "tty": "/dev/ttys3", "status": "busy", "bg": [],
                "entry": {"id": "z", "cwd": TMP, "last_prompt_ts": "2026-12-29T10:00:00Z"}}
        with mock.patch.object(asks.actions, "focus"), mock.patch.object(asks.base, "find_live", return_value=live):
            asks.ask_route([{"sid": "z", "live": True, "tty": "/dev/ttys3"}], "Go", "z")
        self.assertEqual(actions.load_state()["assignments"][0]["prompt0"], self.asg._ts("2026-12-29T10:00:00Z"))

    def test_the_state_is_written_only_when_one_moves(self):
        """ASG-11: the loop writes state.json only when an assignment moves; one with no word back for a day is no longer
        watched."""
        from mycenter.board import watch
        T = int(time.time())  # whole seconds: a prompt's time read back from its ISO text is the same number
        st = {}
        a = self.asg.make(st, "cx", "codex", "codex", "A", "r", now=T - 60, prompt0=T - 100)
        old = self.asg.make(st, "cy", "codex", "codex", "B", "r", now=T - 2 * 86400)
        writes = []
        live = {"cx": self.S("busy", T - 100)}
        with mock.patch.multiple(actions, load_state=lambda: self.asg.normalize(st), update_state=lambda fn: writes.append(fn(self.asg.normalize(st)))):
            for _ in range(3):
                watch.watch_assignments(live)
            self.assertEqual(writes, [], "nothing moved: nothing written")
            watch.watch_assignments({"cx": self.S("busy", T - 1, said="A")})
            self.assertEqual((len(writes), a["state"]), (1, "working"))
        self.assertFalse(self.asg.watchable(old, T))
        self.assertEqual(old["state"], "sent")

    def test_the_limits_spare_what_waits(self):
        """ASG-11: past 300 and past 30 days, an assignment still queued, working or needing the user is kept; settled
        history is what goes."""
        T = 10_000_000
        st = {"stranded": {"f": [{"text": "Lost", "at": T}]}, "pending": {"q": ["Wait"]}}
        f = self.asg.make(st, "f", "claude", "tab", "Lost", None, now=T - 40 * 86400)
        self.asg.settle(st, "f", ["Lost"], "stranded", now=T - 40 * 86400)
        st["stranded"]["f"][0]["asg"] = f["id"]
        q = self.asg.make(st, "q", "claude", "tab", "Wait", None, now=T - 40 * 86400)
        for i in range(400):
            self.asg.copied(st, self.asg.make(st, f"s{i}", "claude", "paste", "T", None, now=T)["id"], True, now=T)
        ids = [x["id"] for x in st["assignments"]]
        self.assertIn(f["id"], ids)
        self.assertIn(q["id"], ids)
        self.assertEqual(len(ids), self.asg.KEEP)

    def test_the_page_gets_them(self):
        from unittest import mock
        from mycenter.board import views
        st = {}
        self.asg.make(st, "gone", "claude", "tab", "T", "r1")
        self.asg.settle(st, "gone", ["T"], "stranded")
        with mock.patch.object(views.actions, "load_state", lambda: st), mock.patch.object(views.core, "live_sessions", return_value=[]):
            d = views.state()
        self.assertEqual([(a["sid"], a["state"], a["rows"]) for a in d["assignments"]], [("gone", "failed", ["r1"])])
