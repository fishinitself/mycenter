"""REC-1..REC-4: the sessions feed: when a session is recapped, what the model reads, how its answer becomes entries."""
import json, os, tempfile, time, unittest
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import recaps


class Due(unittest.TestCase):
    """REC-2: a recap when the turn has ended and something is new, at most once in five minutes."""
    def test_only_enabled_recaps_supply_their_own_session_topic(self):
        e = {"id": "test", "last_prompt": "first request"}
        live = [{"entry": e}]
        cache = {"test": {"task": "First", "sig": recaps.sig_of(e)}}
        with mock.patch.dict(recaps._cache, cache), mock.patch.object(recaps, "settings") as settings:
            settings.return_value = (False, "")
            self.assertEqual(recaps.current_recaps(live), {})
            settings.return_value = (True, "helper")
            self.assertEqual(recaps.current_recaps(live), {"test": {"task": "First", "done": ""}})
            e["last_prompt"] = "new request"
            self.assertEqual(recaps.current_recaps(live), {"test": {"task": "First", "done": ""}})
            e["id"] = "another session"
            self.assertEqual(recaps.current_recaps(live), {})

    def test_the_same_short_prompt_again_is_new(self):
        """#834: "continue" twice is two prompts: the second's time makes the recap's signature new, with no new text
        yet; where a session has no prompt time, its text."""
        one = {"last_text_ts": "T1", "last_prompt": "continue", "last_prompt_ts": "P1"}
        self.assertNotEqual(recaps.sig_of(one), recaps.sig_of(dict(one, last_prompt_ts="P2")))
        self.assertEqual(recaps.sig_of(one), recaps.sig_of(dict(one, last_prompt="go on")), "the time tells it")
        bare = {"last_text_ts": "T1", "last_prompt": "continue"}
        self.assertNotEqual(recaps.sig_of(bare), recaps.sig_of(dict(bare, last_prompt="go on")))
        self.assertEqual(recaps.sig_of({}), "|")

    def test_rules(self):
        now = 10_000
        self.assertTrue(recaps.due("a", "s1", False, now, {}))                                  # never recapped
        self.assertFalse(recaps.due("a", "s1", True, now, {}))                                  # still working
        c = {"a": {"sig": "s1", "at": now - 10, "waits": "other", "on": "person"}}
        self.assertFalse(recaps.due("a", "s1", False, now, c))                                  # nothing new
        self.assertFalse(recaps.due("a", "s2", False, now, c))                                  # new, but too soon
        self.assertTrue(recaps.due("a", "s2", False, now + recaps.GAP, c))                       # new, and time
        self.assertTrue(recaps.due("a", "s1", False, now, {"a": {"sig": "s1", "at": now}}))     # a recap with no "waits": again
        asked = {"a": {"sig": "s1", "at": now - 10, "waits": "other", "on": ""}}
        self.assertFalse(recaps.due("a", "s2", False, now, asked))                                # waits for someone else: the gap holds
        asked["a"]["waits"] = "user"
        self.assertTrue(recaps.due("a", "s2", False, now, asked))                                 # it waited for me, I answered: at once
        self.assertFalse(recaps.due("a", "s1", False, now, asked))                                # ... but only with something new
        self.assertFalse(recaps.due("a", "s2", True, now, asked))                                 # ... and once its turn has ended


class Tail(unittest.TestCase):
    """REC-2, SEC-3: the model reads my prompts, the session's texts and what its tools did in its own words: no commands, no
    results, no side chains."""
    def read(self, recs):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as f:
            f.write("\n".join(json.dumps(r) for r in recs))
        try:
            return recaps.tail(f.name)
        finally:
            os.remove(f.name)

    def test_work_without_words(self):
        def tool(name, **inp):
            return {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": name, "name": name, "input": inp}]}}
        text = self.read([{"type": "user", "message": {"content": "fix it"}},
                          tool("Read", file_path="/x/secret.py"), tool("Bash", command="run --key k1", description="Run the tests"),
                          tool("Bash", command="run --key k1", description="Run the tests"), tool("Edit", file_path="/x/a.py", new_string="body"),
                          {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "Edit", "content": "secret output"}]}},
                          {"type": "assistant", "message": {"content": [{"type": "text", "text": "Passes."}]}},
                          tool("Write", file_path="/x/Edit"), tool("Edit", file_path="/x/b.py"), tool("Bash", command="gh pr create", description="Open the PR")])
        self.assertEqual(text, "User: fix it\n\nClaude did: Run the tests; Edit a.py\n\nClaude: Passes.\n\nClaude did: Edit b.py\n\n"
                         "Claude is doing now, not finished: Write Edit; Open the PR")
        long = recaps._did_line([(i, f"step {i}") for i in range(500)])
        self.assertTrue(len(long) < 900 and long.endswith("step 499"))  # a long work: its latest

    def test_reads(self):
        recs = [{"type": "user", "message": {"content": "fix the radar click"}},
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "Done, PR 407."}, {"type": "tool_use", "name": "Bash"}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "content": "secret output"}]}},
                {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "text", "text": "agent words"}]}}]
        text = self.read(recs)
        self.assertEqual(text, "User: fix the radar click\n\nClaude: Done, PR 407.")


class Feed(unittest.TestCase):
    """REC-1, REC-3, REC-4: one call recaps the queued sessions; each recap is a new entry, newest first."""
    def setUp(self):
        self.saved = (dict(recaps._cache), list(recaps._feed), dict(recaps._pending))
        recaps._cache.clear(); recaps._feed.clear(); recaps._pending.clear()
        recaps._state["loaded"] = True
        from mycenter.services import modelgate
        modelgate.ok()  # SEC-15: no pause left by another test

    def tearDown(self):
        for x, v in zip((recaps._cache, recaps._feed, recaps._pending), self.saved):
            x.clear(); x.update(v) if isinstance(x, dict) else x.extend(v)

    def test_a_busy_week_is_kept(self):  # REC-3a: 1000 entries in the seven days stay, the oldest goes past them
        now = time.time()
        recaps._feed.extend({"sid": f"s{i}", "name": "", "task": "", "done": "x", "next": "", "at": now - 6 * 86400 + i * 500}
                            for i in range(1001))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(recaps, "PATH", os.path.join(d, "recaps.json")):
            recaps._save()
        self.assertEqual(len(recaps._feed), 1000)
        self.assertEqual(recaps._feed[0]["sid"], "s1")

    def run_with(self, answer):
        seen = []
        def ask(text, model, timeout, own_settings=True):
            seen.append(text)
            return answer, 0.001
        with mock.patch.object(recaps, "tail", lambda p: "User: go"), mock.patch.object(recaps, "_save", lambda: None):
            n = recaps.run_once(ask)
        return n, seen

    def test_entries(self):
        recaps._pending.update({"a": {"sig": "1", "path": "p", "first": "radar task", "name": "Board",
                                       "prompt_ts": "2026-01-01T10:05:00Z"},
                                "b": {"sig": "2", "path": "q", "first": "docker", "name": "Docker"}})
        ans = json.dumps({"items": [{"id": 1, "task": "Radar", "done": "PR 407", "next": "check it"},
                                    {"id": 2, "task": "Docker", "done": "built", "next": "push"}]})
        n, seen = self.run_with(ans)
        self.assertEqual((n, len(seen)), (2, 1))  # one call for both
        self.assertIn("radar task", seen[0])
        self.assertEqual(recaps._cache["a"]["prompt_ts"], "2026-01-01T10:05:00Z")
        self.assertNotIn("2026-01-01", seen[0])
        live = [{"entry": {"id": "a"}}]
        got = recaps.items(live)
        self.assertEqual({(x["sid"], x["name"], x["live"]) for x in got}, {("a", "Board", True), ("b", "Docker", False)})
        recaps._pending["a"] = {"sig": "3", "path": "p", "first": "radar task", "name": "Board"}
        self.run_with(json.dumps({"items": [{"id": 1, "task": "Radar", "done": "feed", "next": "release"}]}))
        got = recaps.items(live)
        self.assertEqual([x["sid"] for x in got], ["a", "b"])  # REC-4: one entry per session, the new one on top
        self.assertEqual((got[0]["done"], [y["done"] for y in got[0]["earlier"]]), ("feed", ["PR 407"]))  # its earlier step kept
        self.assertIn("Its last recap", recaps.prompt([({"first": "x", "text": "y"}, recaps._cache["a"])], "English"))
        # REC-6 (#381): an offer the user may take or leave is not waiting for them
        self.assertIn("An offer the user may take or leave", recaps.prompt([({"first": "x", "text": "y"}, None)], "English"))
        # REC-6 (#394): the work in issues it created is not pending
        self.assertIn("The work described in issues the session created", recaps.prompt([({"first": "x", "text": "y"}, None)], "English"))

    def test_change_stamp(self):
        """REC-10: refreshes keep the read stamp, a new decision or result changes it."""
        def step(at, done="Tests passed", waits="none", next_=""):
            recaps._add({"sid": "x", "at": at, "done": done, "waits": waits, "next": next_})
            entry = recaps._feed[-1]
            return entry.get("changed", entry["at"])
        self.assertEqual(step(1), 1)
        self.assertEqual(step(2, "tests passed."), 1)
        self.assertEqual(step(3, waits="user", next_="Publish?"), 3)
        self.assertEqual(step(4, waits="user", next_="Publish?"), 3)
        self.assertEqual(step(5, waits="user", next_="Merge?"), 5)
        self.assertEqual(len(recaps._feed), 1)
        self.assertEqual(step(6, "Merged"), 6)

    def test_one_step_once(self):
        """REC-4: a recap that says the same was done is not a new step; all the steps kept are shown."""
        def say(done, next_="n"):
            recaps._pending["a"] = {"sig": next_, "path": "p", "first": "", "name": "A"}
            self.run_with(json.dumps({"items": [{"id": 1, "task": "t", "done": done, "next": next_, "waits": "none"}]}))
        say("Tests pass.", "ask"); first = recaps._feed[-1]["at"]
        recaps._feed.append({"sid": "b", "name": "B", "task": "", "done": "Tests pass.", "next": "", "at": first})
        say("tests  pass", "open the PR")
        self.assertEqual([x["sid"] for x in recaps._feed], ["b", "a"])  # in place of the last one, on top
        got = recaps.items([])[0]
        self.assertEqual((got["next"], got["earlier"], got["since"]), ("open the PR", [], first))
        for i in range(12):
            say(f"step {i}")
        self.assertEqual(len(recaps.items([])[0]["earlier"]), 12)  # no limit of its own
        self.assertEqual(recaps.items([])[0]["earlier"][-1]["at"], first)
        say("step 3"); self.assertEqual(recaps.items([])[0]["earlier"][0]["done"], "step 11")  # said long ago, not last: a step
        # repeats kept from before: shown once, at the time of the first
        now = time.time()
        recaps._feed[:] = [{"sid": "a", "done": d, "at": now - 100 + i} for i, d in enumerate(["x", "x", "y", "y", "z", "z"])]
        got = recaps.items([])[0]
        self.assertEqual((got["done"], [(y["done"], round(y["at"] - now)) for y in got["earlier"]]), ("z", [("y", -98), ("x", -100)]))

    def test_waits(self):
        """REC-6: whom the session waits for comes with the recap; anything else is no word."""
        recaps._pending.update({"a": {"sig": "1", "path": "p", "first": "", "name": ""}, "b": {"sig": "1", "path": "q", "first": "", "name": ""}})
        n, seen = self.run_with(json.dumps({"items": [{"id": 1, "task": "t", "done": "d", "next": "n", "waits": "other"},
                                                      {"id": 2, "task": "t", "done": "d", "next": "n", "waits": "maybe"}]}))
        self.assertIn('"waits"', seen[0])
        self.assertEqual((recaps._cache["a"]["waits"], recaps._cache["b"]["waits"]), ("other", ""))

    def test_whom_it_waits_for(self):
        """REC-6a: waiting for someone else, the recap says for whom: a person or something that runs, and who; anything
        else is no word; a recap from before that is written again once; waiting() gives it for a live session."""
        recaps._pending.update({k: {"sig": "1", "path": k, "first": "", "name": ""} for k in "abcd"})
        n, seen = self.run_with(json.dumps({"items": [
            {"id": 1, "task": "t", "done": "d", "next": "n", "waits": "other", "on": "person", "who": "  jdoe  "},
            {"id": 2, "task": "t", "done": "d", "next": "n", "waits": "other", "on": "build", "who": "CI's   integration suite" + "x" * 50},
            {"id": 3, "task": "t", "done": "d", "next": "n", "waits": "other", "on": "weather", "who": 7},
            {"id": 4, "task": "t", "done": "d", "next": "n", "waits": "user", "on": "person", "who": "me"}]}))
        self.assertIn('"on"', seen[0])
        self.assertIn('"who"', seen[0])
        c = recaps._cache
        self.assertEqual((c["a"]["on"], c["a"]["who"]), ("person", "jdoe"))
        self.assertEqual((c["b"]["on"], c["b"]["who"][:25], len(c["b"]["who"])), ("build", "CI's integration suitexxx", 40))  # one space, cut
        self.assertEqual((c["c"]["on"], c["c"]["who"]), ("", ""))  # not a kind, not a text: no word
        self.assertNotIn("on", c["d"])  # waits for me: whom is not asked
        recaps._live_sig.update({k: "1" for k in "abd"})  # #457: whom it waits for is its mark's; the recap words whom
        recaps._marks.update({"a": {"mark": "⏳", "since": "2026-12-23T10:00:00Z"}, "b": {"mark": "⏳", "since": "2026-12-23T10:00:00Z"},
                              "d": {"mark": "👉", "since": "2026-12-23T10:00:00Z"}})
        try:
            self.assertEqual([recaps.waiting(k) for k in "abcd"],
                             [{"on": "person", "who": "jdoe"}, {"on": "build", "who": c["b"]["who"]}, None, None])  # c: not live
        finally:
            for k in "abd":
                recaps._live_sig.pop(k, None)
                recaps._marks.pop(k, None)
        now = time.time()  # a recap from before REC-6a ("other" with no "on"): due once, then the gap holds
        self.assertTrue(recaps.due("x", "s1", False, now, {"x": {"sig": "s1", "at": now, "waits": "other"}}))
        self.assertFalse(recaps.due("x", "s1", False, now, {"x": {"sig": "s1", "at": now, "waits": "other", "on": ""}}))

    def test_in_work(self):
        """REC-7, TURN-18 (#457): in work while the session lives and its mark says whom it waits for, whoever (me too:
        the session in Your turn says so); a recap alone decides nothing; news after the mark takes it out."""
        t100 = "1970-01-01T00:01:40.000Z"
        recaps._cache.update({"a": {"sig": "1", "waits": "other"}, "b": {"sig": "1", "waits": "user"}, "c": {"sig": "1", "waits": "none"}, "e": {"sig": "1", "waits": "other"}})
        recaps._live_sig.update({"a": "1", "b": "1", "c": "2", "e": "1"})
        recaps._marks.update({"a": {"mark": "⏳", "since": t100}, "b": {"mark": "👉", "since": t100}, "c": {"mark": "✅", "since": t100}, "e": None})
        try:
            self.assertEqual([recaps.in_work(x) for x in "abcde"], [True, True, True, False, False])  # d has none; e: a recap alone
            self.assertEqual((recaps.in_work("a", 90), recaps.in_work("a", 110)), (True, False))  # news after the mark: not in work
            recaps._live_sig.pop("a")
            self.assertFalse(recaps.in_work("a"))  # the session is gone
        finally:
            for x in "abce":
                recaps._live_sig.pop(x, None)
                recaps._marks.pop(x, None)

    def test_cutoff(self):
        """TURN-7 (#459): a recap keeps the time of the session's last words it read, so the page words with it only the
        question it read; note() takes it when it queues the session."""
        e = {"id": "a", "last_text": "Which one?", "last_text_ts": "2026-12-23T10:00:00Z", "last_ts": "2026-12-23T10:00:00Z", "first_prompt": "go"}
        ag = mock.Mock(name="claude", helper=lambda: True, transcript=lambda s, i: "p")
        ag.name = "claude"
        with mock.patch.object(recaps, "settings", lambda: (True,)), mock.patch.object(recaps.agents, "of", lambda s: ag), \
                mock.patch.object(recaps.modelgate, "open_", lambda gate=None: True), mock.patch.object(recaps, "due", lambda *a: True), \
                mock.patch.object(recaps, "_load", lambda: None):
            recaps.note([({"entry": e}, False)], None)
        self.assertEqual(recaps._pending["a"]["cutoff"], "2026-12-23T10:00:00Z")
        self.run_with(json.dumps({"items": [{"id": 1, "task": "t", "done": "d", "next": "Which one?", "waits": "user"}]}))
        self.assertEqual((recaps._cache["a"]["cutoff"], recaps._feed[-1]["cutoff"]), ("2026-12-23T10:00:00Z",) * 2)
        for d in (recaps._live_sig, recaps._marks, recaps._busy):
            d.pop("a", None)

    def test_bad_answer(self):
        recaps._pending["a"] = {"sig": "1", "path": "p", "first": "", "name": ""}
        self.assertEqual(self.run_with("no json")[0], 0)
        self.assertEqual(recaps._feed, [])
        self.assertNotIn("a", recaps._pending)  # tried again when the session says something new

    def test_off(self):
        with mock.patch.object(recaps.config, "get", lambda: {"radar": {"recaps": False}}):
            self.assertEqual(recaps.settings()[0], False)
        with mock.patch.object(recaps.config, "get", lambda: {"radar": {}}):
            self.assertEqual(recaps.settings(), (True, "haiku"))

    def test_old_entries_go(self):
        recaps._feed.append({"sid": "a", "name": "", "task": "", "done": "", "next": "", "at": time.time() - 8 * 86400})
        self.assertEqual(recaps.items([]), [])


if __name__ == "__main__":
    unittest.main()


class CloseNote(unittest.TestCase):
    """S-17: closing a session offers a note on what the whole session did: one call over its task, its recaps in time
    and the end of its conversation, in the board's language."""
    def setUp(self):
        self.saved = (dict(recaps._cache), list(recaps._feed), dict(recaps._pending))
        recaps._cache.clear(); recaps._feed.clear(); recaps._pending.clear()
        recaps._state["loaded"] = True
        from mycenter.services import modelgate
        modelgate.ok()  # SEC-15: no pause left by another test

    def tearDown(self):
        for x, v in zip((recaps._cache, recaps._feed, recaps._pending), self.saved):
            x.clear(); x.update(v) if isinstance(x, dict) else x.extend(v)

    def note(self, cfg=None, ask_too=True, answer=None):
        calls = []
        def ask(text, model, timeout, own_settings=True):
            calls.append(text)
            return answer or json.dumps({"task": "Review PR 224", "done": ["Reviewed and approved", "Re-reviewed 6428f44, approved again"], "left": "Nothing"}), 0.001
        s = {"entry": {"id": "a", "last_text_ts": "t2", "last_prompt": "go", "first_prompt": "review PR 224"}, "name": "Board"}
        cfg = cfg or {"language": "ru", "radar": {"recaps": True, "model": "haiku"}}
        with mock.patch.object(recaps.tails, "claude", lambda p, chars=0: "User: go"), mock.patch.object(recaps.config, "get", return_value=cfg):
            return recaps.for_close(s, "path", ask if ask_too else None), calls

    def test_the_whole_session(self):
        now = time.time()
        recaps._feed.extend([{"sid": "a", "at": now - 300, "done": "Checked the diff", "next": "comment"},
                             {"sid": "b", "at": now - 200, "done": "Other session", "next": "x"},
                             {"sid": "a", "at": now - 100, "done": "Approved the PR", "next": "nothing"}])
        got, calls = self.note()
        self.assertEqual(got, {"task": "Review PR 224", "done": ["Reviewed and approved", "Re-reviewed 6428f44, approved again"], "left": "Nothing"})
        self.assertEqual(len(calls), 1)
        p = calls[0]
        self.assertLess(p.index("Checked the diff"), p.index("Approved the PR"))  # its steps in time
        self.assertNotIn("Other session", p)
        self.assertIn("in Russian", p)  # the board's language
        self.assertIn("review PR 224", p)

    def test_a_fresh_recap_is_not_enough(self):
        recaps._cache["a"] = {"sig": recaps.sig_of({"last_text_ts": "t2", "last_prompt": "go"}), "at": time.time(), "task": "T", "done": "D", "next": "N", "waits": "none"}
        _, calls = self.note()
        self.assertEqual(len(calls), 1)  # still written for the whole session

    def test_recaps_off_or_nothing_given(self):
        self.assertEqual(self.note({"radar": {"recaps": False}}), (None, []))
        self.assertIsNone(self.note(answer="no json")[0])

    def test_counted_as_its_own(self):
        """CFG-16: the note's call is counted in Usage under its own purpose."""
        seen = {}
        def claude_ask(text, model, timeout, own_settings=True, purpose=None):
            seen["purpose"] = purpose
            return json.dumps({"task": "T", "done": ["D"], "left": "L"}), 0.0
        from mycenter.services import connections
        with mock.patch.object(connections.claude, "ask", claude_ask):
            self.note(ask_too=False)
        self.assertEqual(seen.get("purpose"), "close_note")


class CloseWithoutWaiting(unittest.TestCase):
    """S-17: Close never waits for the note: one still being written is finished by the board and kept with the
    session; a second ask while it is written shares the same call."""
    def setUp(self):
        from mycenter.board import sessionops
        self.ops = sessionops
        sessionops._notes.clear()

    def test_closed_before_the_note(self):
        import threading
        gate, calls, notes = threading.Event(), [], []
        def for_close(s, path):
            calls.append(1); gate.wait(5)
            return {"task": "Review PR 224", "done": ["Approved", "Re-approved"], "left": "Nothing"}
        live = {"tty": "/dev/ttys001", "pid": 1, "status": "idle", "entry": {"id": "a"}}
        with mock.patch.object(recaps, "for_close", for_close), \
                mock.patch.object(self.ops.base, "find_live", return_value=live), \
                mock.patch.object(self.ops.base.INDEX, "find_path", return_value="p"), \
                mock.patch.object(self.ops.base, "add_note", lambda sid, text: notes.append((sid, text))), \
                mock.patch.object(self.ops.actions, "send_exit", return_value="ok") as exit_, \
                mock.patch.object(self.ops.config, "get", return_value={"language": "en"}):
            dialog = threading.Thread(target=self.ops.close_note, args=({"sid": "a"},)); dialog.start()
            time.sleep(0.1)
            t0 = time.time()
            self.assertEqual(self.ops.close_session({"sid": "a", "note": "", "note_later": True}), {"result": "ok"})
            self.assertLess(time.time() - t0, 1)  # closed at once
            exit_.assert_called_once()
            self.assertEqual(notes, [])
            gate.set(); dialog.join(5)
            for _ in range(50):
                if notes:
                    break
                time.sleep(0.05)
        self.assertEqual(len(calls), 1)  # the dialog's call, not a second one
        self.assertEqual(notes, [("a", "Task: Review PR 224\nDone:\n- Approved\n- Re-approved\nNext: Nothing")])

    def test_the_users_words_win(self):
        live = {"tty": "/dev/ttys001", "pid": 1, "status": "idle", "entry": {"id": "a"}}
        notes = []
        with mock.patch.object(self.ops.base, "find_live", return_value=live), \
                mock.patch.object(self.ops.base, "add_note", lambda sid, text: notes.append(text)), \
                mock.patch.object(self.ops.actions, "send_exit", return_value="ok"), \
                mock.patch.object(recaps, "for_close") as fc:
            self.ops.close_session({"sid": "a", "note": "mine", "note_later": True})
        self.assertEqual(notes, ["mine"])
        fc.assert_not_called()

    def test_nothing_to_keep(self):
        self.assertEqual(self.ops.note_text({}, "ru"), "")
        self.assertEqual(self.ops.note_text({"left": "PR"}, "ru"), "Дальше: PR")


class ClosedOutsideTheBoard(unittest.TestCase):
    """S-18: a terminal session closed outside the board gets the note Close would give, once it has been gone a while;
    not when the board closed it, not when noted since its last activity, not at the board's first look."""
    def setUp(self):
        from mycenter.board import sessionops
        self.ops = sessionops
        for d in (sessionops._notes, sessionops._closed_here, sessionops._seen, sessionops._gone_at):
            d.clear()
        sessionops._seeded["done"] = False
        while not sessionops._jobs.empty():
            sessionops._jobs.get()

    @staticmethod
    def live(*sids, last="2026-12-08T10:00:00Z"):
        return {sid: {"tty": "/dev/" + sid, "pid": 1, "status": "idle", "entry": {"id": sid, "last_ts": last}} for sid in sids}

    def watch(self, live, now, notes=None):
        with mock.patch.object(self.ops.actions, "load_state", return_value={"notes": notes or {}}):
            return self.ops.watch_gone(live, now=now, start=False)

    def test_gone_a_while_then_noted(self):
        self.assertEqual(self.watch(self.live("a", "b"), 1000), [])      # the first look only takes in who is live
        self.assertEqual(self.watch(self.live("a", "b"), 1003), [])
        self.assertEqual(self.watch(self.live("b"), 1006), [])           # gone, not yet a while
        self.assertEqual(self.watch(self.live("b"), 1006 + self.ops.GONE_AFTER), ["a"])
        self.assertEqual(self.watch(self.live("b"), 1100), [])           # once
        sid, s = self.ops._jobs.get_nowait()
        self.assertEqual((sid, s["entry"]["id"]), ("a", "a"))
        notes = []
        with mock.patch.object(recaps, "for_close", return_value={"task": "PR 224", "done": ["Approved"], "left": ""}) as fc, \
                mock.patch.object(self.ops.base.INDEX, "find_path", return_value="p"), \
                mock.patch.object(self.ops.base, "add_note", lambda sid, text: notes.append((sid, text))), \
                mock.patch.object(self.ops.config, "get", return_value={"language": "en"}):
            self.ops._note_later(sid, s)
        fc.assert_called_once()
        self.assertEqual(notes, [("a", "Task: PR 224\nDone:\n- Approved")])

    def test_not_while_its_agents_list_is_not_whole(self):
        """#857, AG-10: a terminal session missing from a list that is not whole is not known gone: no close note, however
        long; once the list is whole its time starts again."""
        self.watch(self.live("a", "b"), 1000)
        self.assertEqual(self.watch(self.live("b"), 1002), [])  # gone, its time starts
        unknown = lambda sid, s=None: sid == "a"
        with mock.patch.object(self.ops.actions, "load_state", return_value={"notes": {}}):
            self.assertEqual(self.ops.watch_gone(self.live("b"), now=1003, start=False, unknown=unknown), [])
            self.assertEqual(self.ops.watch_gone(self.live("b"), now=1003 + 10 * self.ops.GONE_AFTER, start=False, unknown=unknown), [])
        self.assertEqual(self.watch(self.live("b"), 1006 + 10 * self.ops.GONE_AFTER), [])
        self.assertEqual(self.watch(self.live("b"), 1006 + 11 * self.ops.GONE_AFTER), ["a"])

    def test_who_is_not_known_gone(self):
        """#857: a session is not known gone while its agent's list is not whole; one whose agent is not known, while any
        agent's is not whole."""
        from mycenter.board import watch
        self.assertFalse(watch._not_known_gone(frozenset())("x", {"agent": "codex"}))
        u = watch._not_known_gone(frozenset({"codex"}))
        self.assertEqual((u("x", {"agent": "codex"}), u("y", {"agent": "claude"}), u("nobody-knows", None)), (True, False, True))

    def test_back_in_time_is_no_close(self):
        self.watch(self.live("a"), 1000)
        self.watch({}, 1003)
        self.assertEqual(self.watch(self.live("a"), 1010), [])           # resumed, or a look that missed it
        self.assertEqual(self.watch(self.live("a"), 1100), [])

    def test_closed_by_the_board(self):
        self.watch(self.live("a", "b"), 1000)
        self.ops.closed_here("a")                                         # Close (its dialog decided) or the power switch
        self.watch(self.live("b"), 1003)
        self.assertEqual(self.watch(self.live("b"), 1100), [])
        self.watch(self.live("a", "b"), 1200)                             # resumed later, then closed in the terminal
        self.watch(self.live("b"), 1203)
        self.assertEqual(self.watch(self.live("b"), 1300), ["a"])

    def test_close_session_marks_it_only_when_exit_went(self):
        s = self.live("a")["a"]
        with mock.patch.object(self.ops.base, "find_live", return_value=s), \
                mock.patch.object(self.ops.actions, "send_exit", return_value="busy"):
            self.ops.close_session({"sid": "a", "note": ""})
        self.assertNotIn("a", self.ops._closed_here)
        with mock.patch.object(self.ops.base, "find_live", return_value=s), \
                mock.patch.object(self.ops.actions, "send_exit", return_value="ok"):
            self.ops.close_session({"sid": "a", "note": ""})
        self.assertIn("a", self.ops._closed_here)

    def test_noted_since_its_last_activity(self):
        self.watch(self.live("a", last="2026-12-08T10:00:00Z"), 1000)
        self.watch({}, 1003)
        later = time.mktime((2026, 12, 8, 23, 0, 0, 0, 0, -1))
        self.assertEqual(self.watch({}, 1100, notes={"a": [{"ts": later, "text": "x"}]}), [])
        self.watch(self.live("b", last="2026-12-08T10:00:00Z"), 1200)
        self.watch({}, 1203)
        self.assertEqual(self.watch({}, 1300, notes={"b": [{"ts": 1.0, "text": "old"}]}), ["b"])  # an older note: a new one

    def test_app_sessions_are_left_out(self):
        self.watch({"a": {"entry": {"id": "a"}, "status": "idle"}}, 1000)   # the Claude app: no terminal tab
        self.watch({"a": {"entry": {"id": "a"}, "status": "idle"}}, 1003)
        self.watch({}, 1006)
        self.assertEqual(self.watch({}, 1100), [])

    def test_several_at_once_one_after_another(self):
        self.watch(self.live("a", "b", "c"), 1000)
        self.watch({}, 1003)
        self.assertEqual(sorted(self.watch({}, 1100)), ["a", "b", "c"])
        self.assertEqual(self.ops._jobs.qsize(), 3)                      # one queue, one worker


class MarkFirst(unittest.TestCase):
    """REC-6, REC-7, TURN-18 (#455): the session's own mark says whom it waits for; its recap only where it has none,
    and the recap still words whom."""

    def says(self, recap, mark):
        cache = {"s": {**recap, "at": 1000}} if recap else {}
        with mock.patch.dict(recaps._cache, cache, clear=True), mock.patch.dict(recaps._live_sig, {"s": "sig"}, clear=True), \
                mock.patch.dict(recaps._marks, {"s": mark}, clear=True):
            return (recaps.in_work("s", 1500), recaps.in_work("s", 2500), recaps.asks_me_since("s"), recaps.waiting("s"), recaps.recap_at("s"))

    def test_the_mark_first(self):
        at = "1970-01-01T00:33:20.000Z"  # 2000
        # the recap said it waits for me; the session's ✅ after it says nothing: it works, from the mark's time
        self.assertEqual(self.says({"waits": "user"}, {"mark": "✅", "words": "Done.", "since": at}), (True, False, None, None, 2000))
        # ⏳: whom comes from the recap's words when the recap says so too
        self.assertEqual(self.says({"waits": "other", "on": "build", "who": "CI"}, {"mark": "⏳", "words": "CI.", "since": at})[3],
                         {"on": "build", "who": "CI"})
        self.assertEqual(self.says(None, {"mark": "⏳", "words": "CI.", "since": at})[3], {"on": "", "who": ""})
        self.assertEqual(self.says({"waits": "none"}, {"mark": "👉", "words": "Merge?", "since": at})[2], 2000)
        # no mark: a recap alone decides nothing (#457)
        self.assertEqual(self.says({"waits": "user"}, None), (False, False, None, None, None))
        self.assertEqual(self.says(None, None), (False, False, None, None, None))


class RecapsOff(unittest.TestCase):
    """#830: whether a session works and the mark it ended its turn with are kept with recaps off too (they route its
    pull requests, REC-7); a session gone works on nothing."""

    def test_state_without_recaps(self):
        at = "1970-01-01T00:33:20.000Z"  # 2000
        s = {"entry": {"id": "s", "turn_mark": {"mark": "⏳", "words": "CI.", "since": at}}}
        with mock.patch.dict(recaps._live_sig, {}, clear=True), mock.patch.dict(recaps._busy, {}, clear=True), \
                mock.patch.dict(recaps._marks, {}, clear=True), mock.patch.dict(recaps._cache, {}, clear=True), \
                mock.patch.object(recaps, "settings", return_value=(False, "")), mock.patch.object(recaps, "_load") as load:
            recaps.note([(s, True)], None)
            self.assertTrue(recaps.in_work("s", 1500), "it works: in work")
            recaps.note([(s, False)], None)
            self.assertEqual((recaps.in_work("s", 1500), recaps.in_work("s", 2500)), (True, False), "its mark, busy no more")
            recaps.note([], None)
            self.assertFalse(recaps.in_work("s", 1500), "gone")
            self.assertEqual((recaps._busy, recaps._marks), ({}, {}))
            load.assert_not_called()

