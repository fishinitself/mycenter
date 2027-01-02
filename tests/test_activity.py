"""ACT-1..ACT-4. Two real transcript formats, in an isolated board home."""
import json
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from home import TMP
from mycenter.sessions import actions, activity, marks
from mycenter.board import watch


def cx(kind, **fields):
    typ = "event_msg" if kind in ("task_started", "task_complete", "turn_aborted") else "response_item"
    return {"type": typ, "payload": dict(fields, type=kind)}


def user(content="private prompt"):
    return {"type": "user", "message": {"content": content}}


def assistant(text="done"):
    return {"type": "assistant", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}


class Activity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = self.root / "projects" / "repo" / "a.jsonl"
        self.b = self.root / "sessions" / "rollout-b.jsonl"
        for path in (self.a, self.b):
            path.parent.mkdir(parents=True)
        self.write(self.b, (0, {"type": "session_meta", "payload": {"id": "b"}}))
        self.path = self.root / "activity.db"
        self.store = activity.Store(self.path)
        self.addCleanup(self.store.close)

    def write(self, path, *pairs):
        with path.open("a") as f:
            for t, rec in pairs:
                stamp = datetime.fromtimestamp(t, timezone.utc).isoformat()
                f.write(json.dumps(dict(rec, timestamp=stamp)) + "\n")

    def sync(self):
        self.store.sync(self.root, self.root)

    def spans(self, **kw):
        return [(i["kind"], i["start"], i["end"]) for i in self.store.intervals(**kw)]

    def test_a_range_reads_only_its_logs(self):
        """ACT-14 (#797): a read of a range gives what an unbounded read gives in it, and takes from SQLite only the
        logs that reach it: 90 days of 100 000 events, a week read holds a twelfth of them."""
        import random
        rnd, day, rows, logs = random.Random(7), 86400, [], []
        kinds = ["started", "tool", "result", "completed", "started", "human", "started", "gap", "external", "started", "others"]
        for n in range(1000):  # a session a log, over 90 days; some logs last days (a wait for me over a weekend)
            path, t = f"/p/{n}.jsonl", rnd.uniform(0, 90 * day)
            logs.append((path, "claude" if n % 2 else "codex", f"s{n}", "", 0, 0, 0, b""))
            for i in range(100):
                k = kinds[rnd.randrange(len(kinds))]
                t += rnd.expovariate(1 / 60) if rnd.random() > 0.002 else 3 * day
                rows.append((path, i, 0, t, k, "c" if k in ("tool", "result") else None))
        with self.store.db:
            self.store.db.executemany("INSERT INTO logs VALUES(?,?,?,?,?,?,?,?)", logs)
            self.store.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", rows)
        a, b = 60 * day, 67 * day
        last = {}
        for path, _, _, t, k, _ in rows:  # in each log's order: its last record
            last[path] = (t, k)
        # #832: also a wait for me still open from before it: a log that ended waiting for me (its last record mine)
        clip = lambda xs: [x for x in xs if x["start"] is not None and x["start"] < b and (x["end"] or x["start"]) > a
                           or x["kind"] == "gap" and x["start"] is not None and a <= x["start"] < b
                           or x["kind"] == "gap" and x.get("open") == "human" and x["start"] < a and last[x["path"]][1] == "human"
                           # #863: a wait on a process or on others from the day before the range
                           or x["kind"] == "gap" and x.get("open") in ("external", "others") and a - day <= x["start"] < a
                           and last[x["path"]][1] == x["open"]]
        every = self.store.intervals()
        want = [dict(i, start=max(i["start"], a) if i["kind"] != "gap" else i["start"], end=min(i["end"], b) if i["end"] is not None else None)
                for i in clip(every)]
        key = lambda i: (i["start"], i["path"], i["offset"], i["kind"])  # spans clipped to a tie at a: any order
        got = self.store.intervals(start=a, end=b)
        self.assertEqual(sorted(got, key=key), sorted(want, key=key))
        self.assertEqual([i["start"] for i in got], sorted(i["start"] for i in got))
        self.assertEqual(self.store.events(start=a, end=b), [e for e in self.store.events() if e["at"] is not None and a <= e["at"] < b])
        _, read = self.store._read(None, a, b)
        self.assertLess(len(list(read)), len(rows) / 6)

    def test_a_wait_still_open_from_before_a_range(self):
        """#832, #863: a range also holds a wait still open from before it: one for me however old; one on a process or
        on others only from the day before it."""
        day = 86400
        logs = [(f"/p/{k}.jsonl", "claude", k, "", 0, 0, 0, b"") for k in ("me", "proc", "ppl", "old")]
        rows = [("/p/me.jsonl", 0, 0, 1.0, "started", None), ("/p/me.jsonl", 1, 0, 2.0, "human", None),
                ("/p/proc.jsonl", 0, 0, 9 * day, "started", None), ("/p/proc.jsonl", 1, 0, 9.5 * day, "external", None),
                ("/p/ppl.jsonl", 0, 0, 9 * day, "started", None), ("/p/ppl.jsonl", 1, 0, 9.6 * day, "others", None),
                ("/p/old.jsonl", 0, 0, 5 * day, "started", None), ("/p/old.jsonl", 1, 0, 5.5 * day, "external", None)]
        with self.store.db:
            self.store.db.executemany("INSERT INTO logs VALUES(?,?,?,?,?,?,?,?)", logs)
            self.store.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)", rows)
        got = {i["sid"]: i["open"] for i in self.store.intervals(start=10 * day, end=11 * day) if i["kind"] == "gap"}
        self.assertEqual(got, {"me": "human", "proc": "external", "ppl": "others"})

    def test_both_agents(self):
        self.write(self.a, (1, user()), (2, assistant("Proceed?")), (4, user()),
                   (6, user("[Request interrupted by user]")))
        self.write(self.b, (1, cx("task_started")), (2, cx("task_complete", last_agent_message="Proceed?")),
                   (4, cx("task_started")), (6, cx("turn_aborted")))
        self.sync()
        for sid in ("a", "b"):
            self.assertEqual(self.spans(sid=sid), [("work", 1, 2), ("human", 2, 4), ("work", 4, 6)])
            self.assertEqual([e["kind"] for e in self.store.events(sid=sid)], ["started", "human", "started", "interrupted"])
        self.assertNotIn(b"private prompt", self.path.read_bytes())

    def test_pull_requests_opened(self):
        """SUM-7 (#569): a PR each agent opened (the URL its `gh pr create` printed) is journaled at its time, as a hash,
        once; it changes no span; a PR only looked at, or Claude's pr-link record, is not one opened; a journal made
        before outcomes reads its logs again."""
        url, other = "https://git.example/o/r/pull/7", "https://git.example/o/r/pull/8"
        bash = lambda i, cmd: {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": i, "name": "Bash", "input": {"command": cmd}}]}}
        res = lambda i, out: {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": i, "content": out}]}}
        self.write(self.a, (1, user()), (1.5, bash("t1", "git push && gh pr create -R o/r --fill")), (2, res("t1", url + "\n")),
                   (2.5, {"type": "pr-link", "prUrl": url}), (2.6, bash("t2", "gh pr view 5")),
                   (2.7, res("t2", "https://git.example/o/r/pull/5")), (2.8, {"type": "pr-link", "prUrl": "https://git.example/o/r/pull/6"}),
                   (3, assistant("Proceed?")))
        plain = self.root / "projects" / "repo" / "c.jsonl"  # the same session with no pr-link records
        self.write(plain, (1, user()), (1.5, bash("t1", "git push && gh pr create -R o/r --fill")), (2, res("t1", url + "\n")),
                   (2.6, bash("t2", "gh pr view 5")), (2.7, res("t2", "https://git.example/o/r/pull/5")), (3, assistant("Proceed?")))
        call = json.dumps({"cmd": "cd repo && gh pr create --title x --body-file b.md"})
        self.write(self.b, (1, cx("task_started")), (2, cx("function_call", name="exec_command", arguments=call, call_id="c1")),
                   (3, cx("function_call_output", call_id="c1", output="Creating pull request\n" + other + "\n")),
                   (4, cx("function_call", name="exec_command", arguments=json.dumps({"cmd": "gh pr view 9"}), call_id="c2")),
                   (5, cx("function_call_output", call_id="c2", output="https://git.example/o/r/pull/9")),
                   (5.2, cx("function_call", name="exec_command", arguments=call, call_id="c3")),
                   (5.5, cx("function_call_output", call_id="c3", output="a pull request already exists: " + other)),
                   (6, cx("task_complete", last_agent_message="Proceed?")))
        self.sync()
        got = sorted(self.store.prs(0, 100).values(), key=lambda x: x[1])
        self.assertEqual((len(got), got[0][0] in ("a", "c"), got[0][1], got[1]), (2, True, 2, ("b", 3)))  # one PR per URL
        self.assertEqual(len(self.store.prs(2.5, 100)), 1)
        self.assertEqual(len(self.store.prs(4, 100)), 0)  # b's PR printed again at 5.5 is not a new one
        self.assertEqual(self.spans(sid="a"), self.spans(sid="c"))  # outcomes change no span
        self.assertNotIn(b"pull/7", self.path.read_bytes())
        self.store.db.execute("DROP TABLE outcomes")
        self.store.db.commit()
        self.store.close()
        self.store = activity.Store(self.path)
        self.addCleanup(self.store.close)
        self.sync()
        self.assertEqual(len(self.store.prs(0, 100)), 2)
        self.assertEqual(sum(1 for _ in self.store.db.execute("SELECT 1 FROM outcomes")), 3)  # a, c and b; pr-link none; #832: "already exists" none

    def test_parallel_tools_and_marks(self):
        self.write(self.b, (1, cx("message", role="developer", content=[{"text": marks.TOKEN}])),
                   (2, cx("task_started")), (3, cx("function_call", call_id="first")),
                   (4, cx("function_call", call_id="second")))
        self.sync()
        self.write(self.b, (5, cx("function_call_output", call_id="first", output="private result")),
                   (6, cx("function_call_output", call_id="second")),
                   (8, cx("task_complete", last_agent_message="⏳ Waiting for checks")), (12, cx("task_started")),
                   (13, cx("task_complete", last_agent_message="👥 Waiting for Ann's review")), (15, cx("task_started")),
                   (16, cx("task_complete", last_agent_message="💡 Another check?")))
        self.sync()
        self.assertEqual(self.spans(), [("work", 2, 3), ("tool", 3, 4), ("tool", 4, 5), ("tool", 5, 6),
                                        ("work", 6, 8), ("external", 8, 12), ("work", 12, 13), ("others", 13, 15), ("work", 15, 16)])  # #667: 👥 its own
        self.assertNotIn(b"private result", self.path.read_bytes())

    def test_a_subagent_is_an_agent_of_its_session(self):
        """ACT-2a (#667): a subagent's log (all sidechain) is the work of an agent of its session; the parent's wait on
        the call that runs it is no work of its own; an old journal reads its logs once more."""
        call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Agent", "input": {}}]}}
        back = {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}]}}
        self.write(self.a, (1, user()), (2, call), (8, back), (9, assistant()))
        sub = self.root / "projects" / "repo" / "a" / "subagents" / "agent-x.jsonl"
        sub.parent.mkdir(parents=True)
        side = lambda r: dict(r, isSidechain=True)
        self.write(sub, (2, side(user("the task"))), (3, side({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "s1", "name": "Bash", "input": {}}]}})),
                   (5, side({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "s1", "content": "ok"}]}})), (7, side(assistant())))
        self.sync()
        self.assertEqual(self.spans(sid="a"), [("work", 1, 2), ("delegate", 2, 8), ("work", 8, 9)])
        self.assertEqual(self.spans(sid="a:agent-x"), [("work", 2, 3), ("tool", 3, 5), ("work", 5, 7)])
        self.assertEqual(activity.parent("a:agent-x"), "a")
        self.store.db.execute("PRAGMA user_version=1")  # a journal from before subagents
        self.store.db.commit()
        again = activity.Store(self.path)
        self.addCleanup(again.close)
        self.assertEqual({r[0] for r in again.db.execute("SELECT size FROM logs")}, {-1})

    def test_a_subagent_works_under_its_sessions_task_of_then(self):
        """#832: a subagent's work takes its session's links as they were then (ABC-1, then ABC-2), its own sid kept."""
        self.write(self.a, (1, user()), (400, assistant()))
        sub = self.root / "projects" / "repo" / "a" / "subagents" / "agent-x.jsonl"
        sub.parent.mkdir(parents=True)
        self.write(sub, (60, dict(user("the task"), isSidechain=True)), (300, dict(assistant(), isSidechain=True)))
        self.store.record_links([("a", 0, ["ABC-1"]), ("a", 180, ["ABC-2"])])
        self.sync()
        got = [(i["sid"], i["start"], i["end"], i["tasks"]) for i in self.store.intervals() if i["sid"] == "a:agent-x" and i["kind"] == "work"]
        self.assertEqual(got, [("a:agent-x", 60, 180, ["ABC-1"]), ("a:agent-x", 180, 300, ["ABC-2"])])
        self.assertEqual([i["tasks"] for i in self.store.intervals(sid="a:agent-x") if i["kind"] == "work"], [["ABC-1"], ["ABC-2"]])
        self.assertEqual(self.store.events(sid="a:agent-x")[0]["tasks"], ["ABC-1"])

    def test_a_span_keeps_its_whole_bounds(self):
        """#836: a wait a task link cuts, or a range clips, keeps its own bounds in "whole"."""
        self.write(self.a, (1, user()), (2, assistant("Proceed?")), (40, user()), (50, assistant()))
        self.store.record_links([("a", 0, ["ABC-1"]), ("a", 10, ["ABC-2"])])
        self.sync()
        human = [(i["start"], i["end"], i["whole"]) for i in self.store.intervals(start=5, end=100) if i["kind"] == "human"]
        self.assertEqual(human, [(5, 10, (2, 40)), (10, 40, (2, 40))])

    def test_one_wait_is_one_whatever_cuts_it_and_says_who_ended_it(self):
        """#859: a question asked with a Bash call beside it: the Bash result cuts the wait, the wait goes on as one
        (both pieces keep its bounds), ended by my answer; a wait for my prompt ends with it; one the agent left by
        itself (a tool call, no word of mine) is the agent's."""
        both = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "AskUserQuestion", "id": "q"},
                                                             {"type": "tool_use", "name": "Bash", "id": "t"}]}}
        on_its_own = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "u"}]}}
        self.write(self.a, (1, user()), (2, both), (5, user([{"type": "tool_result", "tool_use_id": "t"}])),
                   (40, user([{"type": "tool_result", "tool_use_id": "q"}])), (50, assistant("Proceed?")),
                   (60, user()), (70, assistant("Ready?")), (90, on_its_own),
                   (95, user([{"type": "tool_result", "tool_use_id": "u"}])), (99, assistant()))
        self.sync()
        human = [(i["start"], i["end"], i["whole"], i["by"]) for i in self.store.intervals() if i["kind"] == "human"]
        self.assertEqual(human, [(2, 5, (2, 40), "answer"), (5, 40, (2, 40), "answer"), (50, 60, (50, 60), "prompt"),
                                 (70, 90, (70, 90), "agent")])

    def test_a_copy_is_chosen_before_the_range(self):
        """#832, ACT-14: a session's log in two places (sessions and archived_sessions): the one copy an unbounded read
        takes is the one a range reads too, never the other copy's old records."""
        with self.store.db:
            self.store.db.executemany("INSERT INTO logs VALUES(?,?,?,?,?,?,?,?)",
                                      [("/new.jsonl", "codex", "s", "", 20, 9, 0, b""), ("/old.jsonl", "codex", "s", "", 10, 1, 0, b"")])
            self.store.db.executemany("INSERT INTO events VALUES(?,?,?,?,?,?)",
                                      [("/new.jsonl", 0, 0, 500.0, "started", None), ("/new.jsonl", 1, 0, 600.0, "completed", None),
                                       ("/old.jsonl", 0, 0, 100.0, "started", None), ("/old.jsonl", 1, 0, 200.0, "completed", None)])
        self.assertEqual([e["at"] for e in self.store.events()], [500.0, 600.0])
        self.assertEqual(self.store.events(start=0, end=300), [])
        self.assertEqual(self.store.intervals(start=0, end=300), [])

    def test_a_pr_that_exists_is_not_made(self):
        """SUM-7, #832: a `gh pr create` that failed, or said the branch's PR already exists (naming it), made none."""
        url = "https://github.com/acme/app/pull/7"
        call = {"message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "gh pr create --fill"}}]}}
        res = lambda text, err=False: {"message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": text, "is_error": err}]}}
        for text, err, want in ((url, False, url), (url, True, None),
                                (f'a pull request for branch "x" into branch "main" already exists:\n{url}', False, None)):
            state = {}
            self.assertIsNone(activity.made_pr("claude", call, state))
            self.assertEqual(activity.made_pr("claude", res(text, err), state), want, text)
        out = lambda text: {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c", "output": text}}
        run = {"type": "response_item", "payload": {"type": "function_call", "call_id": "c", "arguments": '{"cmd": "gh pr create"}'}}
        for text, want in ((url, url), (f"already exists: {url}", None)):
            state = {}
            activity.made_pr("codex", run, state)
            self.assertEqual(activity.made_pr("codex", out(text), state), want)

    def test_the_end_keeps_what_it_is_open_as(self):  # SUM-1: a wait for me still open is "gap" with open "human"
        self.write(self.a, (1, user()), (2, assistant("Proceed?")))
        self.write(self.b, (1, cx("task_started")))  # another log after it: the first one's end is still its end
        self.sync()
        self.assertEqual(sorted((i["kind"], i["start"], i["end"], i.get("open")) for i in self.store.intervals() if i["sid"] == "a"),
                         [("gap", 2, None, "human"), ("work", 1, 2, None)])

    def test_codex_final_message_and_mismatched_turn(self):
        final = cx("message", role="assistant", phase="final_answer", content=[{"type": "output_text", "text": "Proceed?"}])
        self.write(self.b, (1, cx("task_started")), (3, final), (4, cx("task_complete")),
                   (9, cx("task_started", turn_id="new")), (12, cx("task_complete", turn_id="old")))
        self.sync()
        self.assertEqual(self.spans(), [("work", 1, 4), ("human", 4, 9), ("gap", 9, None)])

    def test_existing_link_starts_at_first_observation(self):
        self.write(self.a, (1, user()), (10, assistant()))
        self.store.sync_links([], {"a": ["ABC-1"]}, 4)
        self.store.sync_links([], {"a": ["ABC-1"]}, 7)
        self.sync()
        self.assertEqual(self.spans(task="ABC-1"), [("work", 4, 10)])
        self.assertEqual(self.store.events()[0]["tasks"], [])

    def test_claude_tools(self):
        call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "id": "t"}]}}
        self.write(self.a, (1, user()), (2, call), (5, user([{"type": "tool_result", "tool_use_id": "t"}])),
                   (8, assistant()))
        self.sync()
        self.assertEqual(self.spans(), [("work", 1, 2), ("tool", 2, 5), ("work", 5, 8)])

    def test_restart_partial_append_archive_and_recap_independence(self):
        self.write(self.b, (1, cx("task_started")))
        with self.b.open("a") as f:
            f.write('{"timestamp":"1970-01-01T00:00:05Z",')
        self.sync()
        self.assertEqual(self.spans(), [("gap", 1, None)])
        with self.b.open("a") as f:
            f.write('"type":"event_msg","payload":{"type":"task_complete"}}\n')
        with closing(activity.Store(self.path)) as reopened:
            reopened.sync(self.root, self.root)
            original = reopened.events()
        for recap in ("{}", '{"feed":[{"sid":"b","at":42}]}'):
            (self.root / "recaps.json").write_text(recap)
            self.sync()
            self.assertEqual(self.store.events(), original)
        with closing(activity.Store(self.root / "new.db")) as clean:
            clean.sync(self.root, self.root)
            self.assertEqual(clean.events(), original)
        archive = self.root / "archived_sessions"
        archive.mkdir()
        self.b.rename(archive / self.b.name)
        self.sync()
        self.assertEqual(self.spans(), [("work", 1, 5)])

    def test_retention_and_duplicate_archive(self):
        self.write(self.b, (1, cx("task_started")), (5, cx("task_complete")))
        self.sync()
        archive = self.root / "archived_sessions"
        archive.mkdir()
        (archive / self.b.name).write_bytes(self.b.read_bytes())
        self.sync()
        self.assertEqual(self.spans(), [("work", 1, 5)])
        self.store.sync(None, None)
        self.assertEqual(self.spans(), [("work", 1, 5)])

    def test_claude_separate_boundary(self):
        msg = assistant()
        msg["message"]["stop_reason"] = None
        self.write(self.a, (1, user()), (3, msg))
        self.sync()
        self.assertEqual(self.spans(), [("gap", 1, None)])
        self.write(self.a, (4, {"type": "system", "subtype": "turn_duration"}))
        self.sync()
        self.assertEqual(self.spans(), [("work", 1, 4)])

    def test_gaps(self):
        self.write(self.b, (1, cx("task_complete")), (2, cx("task_started")), (100, cx("task_started")),
                   (101, cx("task_complete")))
        self.write(self.a, (10, user()))
        with self.a.open("a") as f:
            f.write("broken\n")
        self.write(self.a, (20, assistant()))
        self.sync()
        self.assertEqual(self.spans(), [("gap", 1, None), ("gap", 2, None), ("gap", 10, None),
                                        ("gap", 20, None), ("work", 100, 101)])
        self.assertTrue(all(i["complete"] == (i["kind"] == "work") for i in self.store.intervals()))

    def test_parallel_sessions_and_task_changes(self):
        self.write(self.a, (100, user()), (1900, assistant()))
        self.write(self.b, (100, cx("task_started")), (1900, cx("task_complete")))
        self.sync()
        self.store.record_links([("a", 100, ["ABC-1"]), ("b", 100, ["ABC-1"])])
        self.assertEqual(self.spans(task="ABC-1"), [("work", 100, 1900)] * 2)
        self.store.record_links([("a", 900, ["ABC-2"])])
        self.assertEqual(self.spans(start=800, end=1200, task="ABC-2"), [("work", 900, 1200)])
        self.assertEqual(self.spans(sid="a", task="ABC-1"), [("work", 100, 900)])
        self.assertEqual([r["tasks"] for r in self.store.events(sid="a")], [["ABC-1"], ["ABC-2"]])
        self.assertEqual(len(self.store.events(100, 1900)), 2)

    def test_worker_and_link_queue(self):
        self.write(self.a, (1, user()), (20, assistant()))
        with patch.object(actions, "STATE_PATH", str(self.root / "state.json")), \
                patch.object(watch.config, "DATA", str(self.root)), patch.object(watch.config, "CLAUDE_HOME", str(self.root)), \
                patch.object(watch.agents.claude, "on", return_value=True), patch.object(watch.agents.codex, "on", return_value=False):
            with patch.object(actions.time, "time", return_value=5):
                actions.update_state(lambda st: st.update(tasks={"ABC-1": ["a"]}))
            with patch.object(actions.time, "time", return_value=10):
                actions.update_state(lambda st: st.update(tasks={}))
            watch.sync_activity(now=30)  # ACT-13: the test's clock, the records are inside the kept term
            watch.sync_activity(now=30)
            self.assertNotIn("activity_links", actions.load_state())
        self.assertEqual(self.spans(task="ABC-1"), [("work", 5, 10)])
        self.assertEqual(self.store.events()[0]["tasks"], [])
        self.assertEqual(self.store.events(sid="b"), [])

    def test_retention(self):
        """ACT-13: older events go and a re-read never brings them back; the last link before the cut stays."""
        D = 86400
        self.write(self.b, (1 * D, cx("task_started")), (1 * D + 60, cx("task_complete")),
                   (5 * D, cx("task_started")), (5 * D + 60, cx("task_complete")))
        self.store.record_links([("b", 10, ["OLD-1"]), ("b", 20, ["ABC-1"])])
        self.store.retain(3, 6 * D)
        self.sync()
        self.assertEqual(self.spans(), [("work", 5 * D, 5 * D + 60)])
        self.assertEqual(self.spans(task="ABC-1"), [("work", 5 * D, 5 * D + 60)])  # the link from before the cut
        self.assertEqual([r["at"] for r in self.store.db.execute("SELECT at FROM links")], [20])
        self.write(self.b, (5 * D + 120, cx("task_started")), (5 * D + 180, cx("task_complete")))
        self.store.db.execute("UPDATE logs SET size=-1,pos=0")  # the whole log is read again from its start
        self.store.retain(3, 6 * D)
        self.sync()
        self.assertEqual([s[1] for s in self.spans()], [5 * D, 5 * D + 120])
        # time passes: what was kept ages out too; a log that is gone and empty leaves no record
        self.store.retain(3, 9 * D)
        self.b.unlink()
        self.store.retain(3, 9 * D)
        self.assertEqual(self.spans(), [])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM logs WHERE agent='codex'").fetchone()[0], 0)

    def test_retention_longer_term_rereads(self):
        D = 86400
        self.write(self.b, (1 * D, cx("task_started")), (1 * D + 60, cx("task_complete")))
        self.store.retain(3, 6 * D)
        self.sync()
        self.assertEqual(self.spans(), [])
        self.store.retain(30, 6 * D)
        self.sync()
        self.assertEqual(self.spans(), [("work", D, D + 60)])

    def test_no_journal(self):
        """ACT-13: activity_days 0 erases the journal and drops link changes."""
        self.write(self.a, (1, user()), (20, assistant()))
        data = self.root / "data"  # not the test's open store: Windows cannot delete an open file
        data.mkdir()
        db = data / "activity.db"
        with patch.object(actions, "STATE_PATH", str(self.root / "state.json")), \
                patch.object(watch.config, "DATA", str(data)), patch.object(watch.config, "CLAUDE_HOME", str(self.root)), \
                patch.object(watch.agents.claude, "on", return_value=True), patch.object(watch.agents.codex, "on", return_value=False):
            actions.update_state(lambda st: st.update(tasks={"ABC-1": ["a"]}))
            with patch.object(watch.config, "get", return_value={"activity_days": 0}):
                watch.sync_activity(now=30)
            self.assertFalse(db.exists())
            self.assertNotIn("activity_links", actions.load_state())
            with patch.object(watch.config, "get", return_value={"activity_days": "x"}):  # a bad value keeps the default
                watch.sync_activity(now=30)
            self.assertTrue(db.exists())
