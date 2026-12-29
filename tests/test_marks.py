"""TURN-13 (#403): the mark's parser, tested by the spec's own table, so the two cannot drift apart; TURN-16: exact
output has neither a mark nor a question."""
import json, os, re, subprocess, sys, tempfile, unittest

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from home import clean_env
from mycenter.sessions import core, marks

HERE = os.path.dirname(os.path.abspath(__file__))


def spec_table():
    """TURN-13's rows: (answer, mark or none or exact, words), with \\n and \\r as written in the spec."""
    with open(os.path.join(HERE, "..", "docs", "rules.md"), encoding="utf-8") as f:
        spec = f.read()
    part = spec[spec.index("TURN-13."):spec.index("TURN-14.")]
    rows = []
    for line in part.split("\n"):
        m = re.fullmatch(r"\| (`` .* ``|`.*`) \| (\S+) \| (`` .* ``|`.*`)? ?\|", line)
        if m:
            def lit(cell):
                cell = cell[3:-3] if cell.startswith("`` ") else cell[1:-1]
                return cell.replace("\\r", "\r").replace("\\n", "\n")
            rows.append((lit(m[1]), m[2], lit(m[3]) if m[3] else None))
    return rows


class Parser(unittest.TestCase):
    def test_the_spec_table(self):
        """Every row of TURN-13's table, the parser's answer as the spec gives it."""
        rows = spec_table()
        self.assertGreaterEqual(len(rows), 30, "the table was read")
        for text, want, words in rows:
            with self.subTest(text=text):
                got = marks.parse(text)
                if want in marks.MARKS:
                    self.assertEqual(got, (want, words))
                else:
                    self.assertIsNone(got)
                    self.assertEqual(marks.is_exact(text), want == "exact")

    def test_the_marks_and_more(self):
        """What the table does not spell: a ``` fence, a fence closed with a longer one, a mark after a closed fence,
        an empty answer, a tab after the mark, every skin tone, a list after the marked paragraph."""
        self.assertIsNone(marks.parse("Intro.\n\n```\n👉 Choose\n```"))
        self.assertEqual(marks.parse("```\ncode\n````\n\n👉 Choose"), ("👉", "Choose"))
        self.assertIsNone(marks.parse(""))
        self.assertIsNone(marks.parse(None))
        self.assertEqual(marks.parse("👉\tChoose"), ("👉", "Choose"))
        for tone in range(0x1F3FB, 0x1F400):
            self.assertEqual(marks.parse("👉" + chr(tone) + " Choose"), ("👉", "Choose"))
        self.assertIsNone(marks.parse("👉 Choose:\n\n- a\n- b"))
        self.assertTrue(marks.is_exact('[1, 2]'))
        self.assertTrue(marks.is_exact('"Retry? Ask again."'), "any JSON value is exact output")
        self.assertFalse(marks.is_exact("Done."))
        self.assertFalse(marks.is_exact("Intro.\n\n```\ncode\n```"))


class Tracker(unittest.TestCase):
    """TURN-12, TURN-14, TURN-15 (#403): what the corpus cannot show of the reader's shadow."""

    def test_one_message_in_several_records(self):
        """Claude writes a message's text blocks in records of their own, with one message id: they make one answer
        (a fence opened in the first holds the mark of the second)."""
        e = core.Entry(id="s", path="x.jsonl")
        rx = core.key_re()
        e.feed({"type": "attachment", "attachment": {"type": "hook_additional_context", "hookEvent": "SessionStart", "content": [marks.TOKEN]}}, rx)
        for text in ("Example:\n~~~", "👉 Choose"):
            e.feed({"type": "assistant", "timestamp": "2026-12-21T10:00:00.000Z", "message": {"id": "m1", "role": "assistant", "content": [{"type": "text", "text": text}]}}, rx)
        self.assertIsNone(marks.result(e.marks)["mark"])
        e.feed({"type": "assistant", "timestamp": "2026-12-21T10:00:01.000Z", "message": {"id": "m2", "role": "assistant", "content": [{"type": "text", "text": "👉 Choose"}]}}, rx)
        self.assertEqual(marks.result(e.marks)["mark"], "👉", "another message replaces the candidate")

    def test_one_retry_a_turn(self):
        """A second request for a mark in the same turn is no repair; a bare repair leaves the answer unmarked, at its time."""
        st = marks.state()
        marks.instructed(st, marks.TOKEN)
        marks.answer(st, "Which region?", "t1")
        self.assertEqual(marks.result(st)["since"], "t1")
        marks.stop_hook(st, marks.REPAIR_PREFIX + " please")
        self.assertEqual((marks.result(st)["mark"], marks.result(st)["since"]), (None, "t1"), "asked, not answered yet")
        marks.answer(st, "👉", "t2")
        self.assertEqual({k: marks.result(st)[k] for k in ("mark", "since", "repaired")}, {"mark": None, "since": "t1", "repaired": True})
        marks.stop_hook(st, marks.REPAIR_PREFIX + " again")
        self.assertIsNone(marks.result(st), "one retry a turn")

    def test_parsed_on_the_whole_text(self):
        """A fence opened more than the kept text before the mark still holds it; long JSON stays exact output."""
        st = marks.state()
        marks.instructed(st, marks.TOKEN)
        marks.answer(st, "~~~\n" + "x\n" * marks.CAP + "\n👉 Choose", "t")
        self.assertIsNone(marks.result(st)["mark"])
        marks.answer(st, "[" + ", ".join(["1"] * marks.CAP) + "]", "t")
        self.assertTrue(marks.result(st)["exact"])
        marks.answer(st, "x" * (marks.CAP + 5), "t", "m")
        marks.answer(st, "👉 Choose", "t", "m")
        self.assertIsNone(marks.result(st)["mark"], "a message joined past the kept text is not read")

    def test_the_instruction_counts_from_when_it_came(self):
        """A resume's SessionStart context does not mark an answer from before it (TURN-12)."""
        st = marks.state()
        marks.answer(st, "👉 Choose", "t1")
        marks.instructed(st, marks.TOKEN)
        self.assertIsNone(marks.result(st)["mark"])
        marks.answer(st, "👉 Choose", "t2")
        self.assertEqual(marks.result(st)["mark"], "👉")

    def test_a_failed_claude_turn(self):
        """An API error (a synthetic reply) and a StopFailure leave the turn with no answer (TURN-14)."""
        rx = core.key_re()
        for failure in ({"type": "assistant", "isApiErrorMessage": True, "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "API Error"}]}},
                        {"type": "attachment", "attachment": {"type": "hook_success", "hookEvent": "StopFailure", "content": ""}}):
            e = core.Entry(id="s", path="x.jsonl")
            e.feed({"type": "attachment", "attachment": {"type": "hook_additional_context", "hookEvent": "SessionStart", "content": [marks.TOKEN]}}, rx)
            e.feed({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "👉 Choose"}]}}, rx)
            e.feed(failure, rx)
            self.assertIsNone(marks.result(e.marks))
            self.assertNotIn("marks", e.to_dict(), "the shadow is not passed on")
            self.assertIn("marks", e.to_index())

    def test_codex_turns(self):
        """Codex: a completion of another turn, a failed one, and a reader that came in mid-turn give no answer."""
        st = marks.state()
        marks.instructed(st, marks.TOKEN)
        marks.turn_started(st, "b")
        marks.turn_ended(st, "a", "👉 Old?", "t")
        self.assertIsNone(marks.result(st), "a completion of an earlier turn")
        marks.turn_started(st, "c")
        marks.answer(st, "👉 Choose", "t")
        marks.turn_ended(st, "c", None, "t", failed=True)
        self.assertIsNone(marks.result(st), "a failed turn")
        marks.came_in_mid_turn(st)
        marks.answer(st, "👉 Choose", "t")
        marks.turn_ended(st, "d", "👉 Choose", "t")
        self.assertIsNone(marks.result(st), "a turn read from its middle")
        marks.turn_started(st, "e")
        marks.answer(st, "Working.", "t")
        marks.turn_ended(st, "e", "👉 Choose", "t2")
        self.assertEqual((marks.result(st)["mark"], marks.result(st)["since"]), ("👉", "t2"))

    def test_codex_reader_sees_the_hooks(self):
        """Codex's rollout: the SessionStart context with the token turns marks on, and the Stop hook's request, a user
        message that starts with the prefix, makes the next answer a repair and is not my words (TURN-12, TURN-15)."""
        from mycenter.sessions import codexlog
        path = os.path.join(TMP, "rollout-marks.jsonl")
        msg = lambda role, text: {"type": "response_item", "timestamp": "2026-12-21T10:00:00.000Z", "payload": {
            "type": "message", "role": role, "content": [{"type": "output_text" if role == "assistant" else "input_text", "text": text}]}}
        recs = [msg("developer", marks.INSTRUCTION), msg("user", "Deploy it"),
                {"type": "event_msg", "timestamp": "2026-12-21T10:00:00.000Z", "payload": {"type": "task_started", "turn_id": "t1"}},
                msg("assistant", "Which region should I use?"), msg("user", marks.REPAIR), msg("assistant", "👉 Pick the region.")]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in recs) + "\n")
        log = codexlog.Log()
        e = log.update("cx", path)
        r = marks.result(e.marks)
        self.assertEqual((r["on"], r["mark"], r["words"], r["repaired"]), (True, "👉", "Pick the region.", True))
        self.assertEqual(e.last_prompt, "Deploy it", "the hook's request is not my words")

    def test_the_kept_text_is_bounded(self):
        st = marks.state()
        marks.answer(st, "x" * (marks.CAP * 2) + "\n\n✅ Done.", "t", "m")
        marks.answer(st, "More.", "t", "m")
        self.assertLessEqual(len(st["c"]["tail"]), marks.CAP)
        self.assertLessEqual(len(json.dumps(st)), marks.CAP + 4 * marks.WORDS)


class Hooks(unittest.TestCase):
    """TURN-12, TURN-15, TURN-16, TURN-18 (#407): the plugin's hooks give the instruction and ask once for a missing
    mark, in Claude Code and Codex, never in a headless run, and count each stop once, totals only."""
    ROOT = os.path.dirname(HERE)

    def setUp(self):
        self.data = tempfile.mkdtemp(dir=TMP)

    def hook(self, name, inp, **env):
        env = clean_env(**{"MYCENTER_HOME": self.data, "MYCENTER_PORT": "1", **env})
        env = {k: v for k, v in env.items() if not k.startswith("CODEX_")}
        r = subprocess.run([sys.executable, os.path.join(self.ROOT, "hooks", name)], input=json.dumps(inp), capture_output=True,
                           text=True, timeout=30, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout) if r.stdout.strip() else None

    def transcript(self, *texts, repair=None):
        path = os.path.join(self.data, "t.jsonl")
        recs = [{"type": "user", "message": {"role": "user", "content": "Do it"}}]
        for i, t in enumerate(texts):
            recs.append({"type": "assistant", "message": {"id": f"m{i}", "role": "assistant", "content": [{"type": "text", "text": t}]}})
        if repair is not None:
            recs.append({"type": "attachment", "attachment": {"type": "hook_blocking_error", "hookEvent": "Stop", "blockingError": {"blockingError": marks.REPAIR}}})
            recs.append({"type": "assistant", "message": {"id": "r", "role": "assistant", "content": [{"type": "text", "text": repair}]}})
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(json.dumps(r) for r in recs) + "\n")
        return path

    def stats(self):
        try:
            with open(os.path.join(self.data, "marks-stats.json")) as f:
                return json.load(f)
        except OSError:
            return {}

    def test_the_instruction(self):
        out = self.hook("marks.py", {"session_id": "s"}, CLAUDE_CODE_ENTRYPOINT="cli")
        self.assertIn(marks.TOKEN, out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIsNotNone(self.hook("marks.py", {"session_id": "s"}), "Codex too")
        self.assertIsNone(self.hook("marks.py", {"session_id": "h"}, CLAUDE_CODE_ENTRYPOINT="sdk-cli"), "not in claude -p")
        with open(os.path.join(self.data, "marks-sessions.json")) as f:
            self.assertEqual(json.load(f), ["s"], "the sessions told, once each; not the headless one")

    def test_only_where_the_instruction_went(self):
        """A session the SessionStart hook never told (open when the plugin was updated, or its hook not trusted) is
        never asked for a mark; it is counted as uninstructed."""
        path = self.transcript("Which region should I use?")
        self.assertIsNone(self.hook("stop.py", {"session_id": "other", "transcript_path": path, "stop_hook_active": False}, CLAUDE_CODE_ENTRYPOINT="cli"))
        self.hook("marks.py", {"session_id": "other"}, CLAUDE_CODE_ENTRYPOINT="cli")
        self.assertIsNotNone(self.hook("stop.py", {"session_id": "other", "transcript_path": path, "stop_hook_active": False}, CLAUDE_CODE_ENTRYPOINT="cli"))
        self.assertEqual(self.stats(), {"claude": {"cli": {"uninstructed": 1, "asked": 1}}})
        if os.name != "nt":  # POSIX rights
            self.assertEqual(oct(os.stat(os.path.join(self.data, "marks-sessions.json")).st_mode & 0o777), "0o600")

    def test_claude_stop(self):
        self.hook("marks.py", {"session_id": "s"}, CLAUDE_CODE_ENTRYPOINT="cli")
        ask = lambda path, **kw: self.hook("stop.py", {"session_id": "s", "transcript_path": path, "stop_hook_active": False, **kw}, CLAUDE_CODE_ENTRYPOINT="cli")
        out = ask(self.transcript("Which region should I use?"))
        self.assertEqual(out, {"decision": "block", "reason": marks.REPAIR})
        self.assertIsNone(ask(self.transcript("Done.\n\n✅ Deployed.")))
        self.assertIsNone(ask(self.transcript('{"a": "Retry? Ask again."}')), "exact output")
        self.assertIsNone(ask(self.transcript("Which region?", repair="👉 Pick the region."), stop_hook_active=True), "never twice")
        self.assertIsNone(ask(self.transcript("Which region?", repair="👉"), stop_hook_active=True))
        self.assertIsNone(self.hook("stop.py", {"session_id": "s", "transcript_path": self.transcript("Which region?"), "stop_hook_active": False},
                                    CLAUDE_CODE_ENTRYPOINT="sdk-cli"), "not in claude -p")
        self.assertEqual(self.stats(), {"claude": {"cli": {"asked": 1, "marked": 1, "exact": 1, "repaired": 1, "repair_failed": 1}}})
        self.assertNotIn("region", json.dumps(self.stats()), "totals only")

    def test_codex_stop(self):
        self.hook("marks.py", {"session_id": "s"})
        ask = lambda text, active=False: self.hook("stop.py", {"session_id": "s", "turn_id": "t", "stop_hook_active": active, "last_assistant_message": text})
        self.assertEqual(ask("Which region should I use?"), {"decision": "block", "reason": marks.REPAIR})
        self.assertIsNone(ask("💡 I can add tests too."))
        self.assertIsNone(ask("👉 Pick the region.", active=True))
        self.assertEqual(self.stats(), {"codex": {"codex": {"asked": 1, "marked": 1, "repaired": 1}}})

    def test_a_changed_instruction_reaches_open_sessions(self):
        """TURN-12a (#607): a session told an older version gets the current one once, with its next prompt."""
        with open(os.path.join(self.data, "marks-sessions.json"), "w") as f:
            json.dump(["old"], f)  # told before versions: the old instruction
        out = self.hook("prompt.py", {"session_id": "old"}, CLAUDE_CODE_ENTRYPOINT="cli")
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("👥", out["hookSpecificOutput"]["additionalContext"])
        self.assertIn(marks.TOKEN, out["hookSpecificOutput"]["additionalContext"])
        self.assertIsNone(self.hook("prompt.py", {"session_id": "old"}, CLAUDE_CODE_ENTRYPOINT="cli"), "once")
        self.hook("marks.py", {"session_id": "new"}, CLAUDE_CODE_ENTRYPOINT="cli")
        self.assertIsNone(self.hook("prompt.py", {"session_id": "new"}, CLAUDE_CODE_ENTRYPOINT="cli"), "told the current one at its start")
        self.assertIsNone(self.hook("prompt.py", {"session_id": "h"}, CLAUDE_CODE_ENTRYPOINT="sdk-cli"), "not in claude -p")
        with open(os.path.join(self.data, "marks-sessions.json")) as f:
            self.assertEqual(sorted(json.load(f)), ["new", "old"])
        st = marks.state()
        marks.instructed(st, "MY CENTER (mycenter-marks/1): ...")
        self.assertTrue(st["on"], "an older version counts as told")

    def test_the_hooks_take_the_boards_words(self):
        """TURN-12b (#665): a process keeps the hooks it started with; they take the instruction, its version, the
        repair and the reading of a mark from the running board, the newest code, and their own only without it."""
        import http.server, threading
        seen = []

        class Board(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
                seen.append((self.path, self.headers.get("X-Token")))
                out = {"/api/hook/marks": {"token": "mycenter-marks/9", "instruction": "NEW (mycenter-marks/9) 🦉",
                                           "refresh": "NEW REFRESH 🦉", "repair": "NEW REPAIR 🦉"},
                       "/api/hook/mark": {"result": {"on": True, "mark": "🦉" if "🦉" in json.dumps(body, ensure_ascii=False) else None,
                                                     "words": "x", "since": None, "repaired": False, "exact": False}}}[self.path]
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Board)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        with open(os.path.join(self.data, "token"), "w") as f:
            f.write("tok")
        port = str(srv.server_address[1])
        run = lambda name, inp: self.hook(name, inp, CLAUDE_CODE_ENTRYPOINT="cli", MYCENTER_PORT=port)
        self.assertEqual(run("marks.py", {"session_id": "s"})["hookSpecificOutput"]["additionalContext"], "NEW (mycenter-marks/9) 🦉")
        self.assertIsNone(run("prompt.py", {"session_id": "s"}), "told the board's version at its start")
        with open(os.path.join(self.data, "marks-versions.json"), "w") as f:
            json.dump({"s": "mycenter-marks/3"}, f)  # told by an older board
        self.assertEqual(run("prompt.py", {"session_id": "s"})["hookSpecificOutput"]["additionalContext"], "NEW REFRESH 🦉")
        ask = lambda *texts: run("stop.py", {"session_id": "s", "transcript_path": self.transcript(*texts), "stop_hook_active": False})
        self.assertEqual(ask("Which region?"), {"decision": "block", "reason": "NEW REPAIR 🦉"})
        self.assertIsNone(ask("🦉 a mark only the board knows"), "the board reads the mark")
        self.assertTrue(seen and all(t == "tok" for _, t in seen), "with the board's token")

    def test_the_hooks_are_wired(self):
        """Both agents run hooks/hooks.json: the instruction at every session start, the Stop hook at every stop."""
        with open(os.path.join(self.ROOT, "hooks", "hooks.json")) as f:
            hooks = json.load(f)["hooks"]
        starts = [h for e in hooks["SessionStart"] if not e.get("matcher") for h in e["hooks"]]
        self.assertTrue(any("hooks/marks.py" in h["command"] and not re.search(r"(?<!2)>\s*/dev/null", h["command"]) for h in starts),
                        "the instruction's output reaches the session (every start: new, resume, clear, compact)")
        self.assertTrue(any("hooks/stop.py" in h["command"] for e in hooks["Stop"] for h in e["hooks"]))
        self.assertTrue(any("hooks/prompt.py" in h["command"] and not re.search(r"(?<!2)>\s*/dev/null", h["command"])
                            for e in hooks["UserPromptSubmit"] for h in e["hooks"]), "TURN-12a: its context reaches the session")


if __name__ == "__main__":
    unittest.main()
