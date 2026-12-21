"""TURN-13 (#403): the mark's parser, tested by the spec's own table, so the two cannot drift apart; TURN-16: exact
output has neither a mark nor a question."""
import json, os, re, unittest

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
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

    def test_the_kept_text_is_bounded(self):
        st = marks.state()
        marks.answer(st, "x" * (marks.CAP * 2) + "\n\n✅ Done.", "t", "m")
        marks.answer(st, "More.", "t", "m")
        self.assertLessEqual(len(st["c"]["tail"]), marks.CAP)
        self.assertLessEqual(len(json.dumps(st)), marks.CAP + 4 * marks.WORDS)


if __name__ == "__main__":
    unittest.main()
