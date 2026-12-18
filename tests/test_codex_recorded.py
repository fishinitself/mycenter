"""CX-22 (#301): the board's reader of Codex's session records against the shape of real ones, recorded from Codex's
own files by bin/record_codex.py (tests/recorded/codex/rollout.json: keys and types, no texts)."""
import json, os, re, tempfile, time, unittest

from home import ROOT, TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.sessions import codexlog

REC = os.path.join(ROOT, "tests", "recorded", "codex")
NOW = time.time()


def recorded():
    with open(os.path.join(REC, "rollout.json"), encoding="utf-8") as f:
        return json.load(f)


def at(x, path):
    """The shape at a dotted path ("payload.content[].text"); KeyError when the real records never had it."""
    for part in path.split("."):
        many = part.endswith("[]")
        x = x[part[:-2] if many else part]
        if many:
            x = x[0]
    return x


def fill(shape, **values):
    """A record of this shape, its texts and times made up here; `values` by dotted path."""
    rec = json.loads(json.dumps(shape))
    for path, v in values.items():
        *head, last = path.split(".")
        x = rec
        for part in head:
            x = x[part[:-2]][0] if part.endswith("[]") else x[part]
        x[last] = v
    return rec


class Recorded(unittest.TestCase):
    def setUp(self):
        self.rec = recorded()
        self.kinds = self.rec["kinds"]

    def test_the_reader_knows_every_kind(self):
        """A kind Codex writes that the reader neither reads nor passes by on purpose fails here: re-record after a
        Codex update (bin/record_codex.py), then put the new kind in codexlog.HANDLED or IGNORED."""
        self.assertEqual(sorted(set(self.kinds) - codexlog.HANDLED - codexlog.IGNORED), [])
        self.assertEqual(sorted(codexlog.HANDLED - set(self.kinds)), [])  # the reader reads nothing Codex stopped writing
        self.assertEqual(codexlog.HANDLED & codexlog.IGNORED, set())

    def test_the_fields_the_reader_reads_are_there(self):
        k = self.kinds
        need = {"session_meta/": ["timestamp", "payload.cwd", "payload.originator", "payload.parent_thread_id"],
                "turn_context/": ["payload.model", "payload.effort"],
                "response_item/message": ["payload.role", "payload.content[].type", "payload.content[].text"],
                "response_item/function_call": ["payload.call_id", "payload.name"],
                "response_item/custom_tool_call": ["payload.call_id", "payload.name"],
                "response_item/function_call_output": ["payload.call_id"],
                "response_item/custom_tool_call_output": ["payload.call_id"],
                "event_msg/task_complete": ["payload.last_agent_message"]}
        for kind, paths in need.items():
            for p in paths:
                with self.subTest(kind=kind, path=p):
                    at(k[kind], p)
        self.assertEqual(at(k["event_msg/task_started"], "payload.type"), "task_started")
        v = self.rec["values"]
        self.assertLessEqual({"user", "assistant"}, set(v["role"]))
        self.assertLessEqual({"input_text", "output_text"}, set(v["type"]))  # the texts _text() takes

    def test_nothing_of_the_user_in_the_recording(self):
        """The recording is in a public repository: no paths, addresses, hosts, issue keys or ids of the user."""
        text = ""
        for name in ("rollout.json", "thread_list.json"):
            with open(os.path.join(REC, name), encoding="utf-8") as f:
                text += f.read()
        for bad in (r"/Users/", r"/home/", r"@", r"https?://", r"\b[A-Z][A-Z0-9]+-\d+\b", r"\.(com|org|net|ru)\b"):
            self.assertIsNone(re.search(bad, text), bad)
        keys: set = set()
        walk = lambda x: [keys.add(k) or walk(v) for k, v in x.items()] if isinstance(x, dict) else [walk(v) for v in x] if isinstance(x, list) else None  # noqa: E731
        walk(recorded())
        self.assertEqual(sorted(k for k in keys if k.startswith("mcp__")), [])  # the names of the user's MCP servers and tools
        uuids = set(re.findall(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text))
        self.assertLessEqual(uuids, {"00000000-0000-4000-8000-000000000000"})

    def test_the_demo_lists_threads_as_codex_does(self):
        """DEMO-13, DEMO-12: the demo's stand-in lists its threads in the shape a real codex's thread/list has: no key
        the real one lacks, the same types where the real one gave a value (null there: unknown, any type)."""
        from mycenter.board import demo
        with open(os.path.join(REC, "thread_list.json"), encoding="utf-8") as f:
            real = json.load(f)["thread"]
        with open(demo.SCENARIO, encoding="utf-8") as f:
            sc = json.load(f)
        root = tempfile.mkdtemp(dir=TMP)
        demo.codex_world(root, sc, os.path.join(root, "home"), time.time())
        with open(os.path.join(root, "codex", "threads.json"), encoding="utf-8") as f:
            threads = json.load(f)
        self.assertTrue(threads)
        for t in threads:
            self.assertEqual(sorted(set(t) - set(real)), [])
            for k, v in t.items():
                if real[k] is not None:
                    with self.subTest(key=k):
                        self.assertIs(type(v), type(real[k]))
            self.assertEqual(set(t["status"]), set(real["status"]))
        for k in ("id", "path", "cwd", "originator", "status", "updatedAt", "createdAt", "name", "gitInfo", "parentThreadId", "agentRole"):
            self.assertIn(k, real)  # what the board reads (agents/codex.py) is in the real answer


class ARealTurn(unittest.TestCase):
    """A turn made of records of the recorded shapes, the kinds the reader passes by among them, as Codex writes it."""

    def setUp(self):
        self.k = recorded()["kinds"]
        self.d = tempfile.mkdtemp(dir=TMP)
        codexlog.LOG.entries.clear()
        codexlog.LOG.state.clear()

    def ts(self, t):
        return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".000Z"

    def rec(self, kind, t, **values):
        return fill(self.k[kind], timestamp=self.ts(t), **values)

    def turn(self, t, calls=1, pad=""):
        k = self.rec
        out = [k("event_msg/task_started", t),
               k("response_item/message", t + 1, **{"payload.role": "user", "payload.content": [{"type": "input_text", "text": "fix the flaky test"}]}),
               k("turn_context/", t + 1, **{"payload.model": "gpt-x", "payload.effort": "medium"})]
        for i in range(calls):
            c = t + 2 + i * 0.01
            out += [k("response_item/reasoning", c), k("event_msg/token_count", c),
                    k("response_item/function_call", c, **{"payload.name": "exec_command", "payload.call_id": "c%d" % i}),
                    k("response_item/function_call_output", c, **{"payload.call_id": "c%d" % i, "payload.output": pad}),
                    k("event_msg/item_completed", c)]
        return out

    def write(self, recs):
        p = os.path.join(self.d, "rollout-x.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")
        return p

    def meta(self, t):
        return self.rec("session_meta/", t, **{"payload.cwd": "/w/repo", "payload.originator": "codex-tui", "payload.parent_thread_id": None})

    def test_a_turn_and_its_end(self):
        t = NOW - 300
        recs = [self.meta(t)] + self.turn(t + 10)
        p = self.write(recs)
        e = codexlog.LOG.update("t", p)
        self.assertEqual((e.cwd, e.first_prompt, e.model, e.effort), ("/w/repo", "fix the flaky test", "gpt-x", "medium"))
        self.assertTrue(codexlog.LOG.in_turn("t"))
        self.assertIsNone(e.pending_tool)  # its call came back
        done = self.rec("event_msg/task_complete", t + 60, **{"payload.last_agent_message": "Fixed: the test waited for a race."})
        self.write(recs + [self.rec("response_item/function_call", t + 30, **{"payload.name": "apply_patch", "payload.call_id": "open"})])
        self.assertEqual(codexlog.LOG.update("t", p).pending_tool, "apply_patch")
        self.write(recs + [done])
        e = codexlog.LOG.update("t", p)
        self.assertFalse(codexlog.LOG.in_turn("t"))
        self.assertEqual(e.last_text, "Fixed: the test waited for a race.")

    def test_a_history_of_several_mb(self):
        """#290 with records as Codex writes them: one turn of several MB, read from its tail on a fresh start, works;
        the turn after it ended does not."""
        t = NOW - 900
        long_turn = self.turn(t + 10, calls=1500, pad="y" * 2500)
        p = self.write([self.meta(t)] + long_turn)
        self.assertGreater(os.path.getsize(p), 3 * codexlog.TAIL)
        codexlog.LOG.update("t", p)
        self.assertTrue(codexlog.LOG.in_turn("t"))
        codexlog.LOG.entries.clear()
        codexlog.LOG.state.clear()
        self.write([self.meta(t)] + long_turn + [self.rec("event_msg/task_complete", t + 800, **{"payload.last_agent_message": "done"})])
        codexlog.LOG.update("t", p)
        self.assertFalse(codexlog.LOG.in_turn("t"))


if __name__ == "__main__":
    unittest.main()
