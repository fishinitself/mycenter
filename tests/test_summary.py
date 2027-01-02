"""SUM-1..SUM-5 (#561): the Summary's numbers from the Activity Log's intervals and my prompts."""
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from home import TMP
from mycenter.rules import summary
from mycenter.board import summary as page

H = 3600
DAY = 24 * H


def iv(kind, start, end, sid="a", tasks=(), by="prompt"):
    """An interval as the journal gives it; a wait for me ended by my prompt unless by says else (#859)."""
    return {"kind": kind, "start": start, "end": end, "sid": sid, "tasks": list(tasks), **({"by": by} if kind == "human" else {})}


class Numbers(unittest.TestCase):
    def test_example_of_the_epic(self):
        """SUM-1, SUM-2: two agents on one task 10:00-10:30, my prompts at 10:05 and 10:10: 60 agent-minutes, two in
        parallel; my time 10:03..10:20 (the lead before the first, the gap between, the full credit after the last)."""
        ivs = [iv("work", 10 * H, 10.5 * H, "a"), iv("work", 10 * H, 10.5 * H, "b")]
        d = summary.day(ivs, [10 * H + 300, 10 * H + 600], 0, DAY)
        self.assertEqual(d["agent"], H)
        self.assertEqual(d["you"], 1020)
        self.assertEqual((d["parallel"], d["peak"]), (2.0, 2))
        self.assertEqual(d["alone"], 2 * (1800 - 1020))  # #567: each agent's time outside my presence
        self.assertEqual(d["buckets"][60][0], 2.0)  # 10:00-10:10: two agents all the step
        self.assertEqual(len(d["buckets"]), 144)

    def test_one_agent_on_its_own(self):
        """SUM-1 (#567): one prompt, then the agent works two hours alone: parallel 1, not agent time over my day;
        on its own all but the 10 minutes after my prompt."""
        d = summary.day([iv("work", 9 * H, 11 * H)], [9 * H], 0, DAY)
        self.assertEqual((d["parallel"], d["peak"], d["you"], d["alone"]), (1.0, 1, 720, 2 * H - 600))

    def test_a_wait_still_open_counts_up_to_now_today(self):
        """SUM-1: on today, a wait for me still open counts to now and stretches my workday to now; it has no response
        time yet. Another day ignores now."""
        ivs = [iv("work", 10 * H, 11 * H), dict(iv("human", 11 * H, 13 * H), open=True)]
        d = summary.day(ivs, [10 * H], 0, DAY, 13 * H)
        self.assertEqual((d["wait"], d["w1"], d["resp"]), (2 * H, 13 * H, None))
        self.assertEqual(summary.day(ivs, [10 * H], 0, DAY)["wait"], 0)  # no now: the workday ends at my last prompt

    def test_the_peak_is_a_moment_not_a_step(self):
        """SUM-1a (#667): four agents together for three minutes peak at 4, though the 10-minute step averages ~1.6;
        a span that ends where another starts is not beside it."""
        ivs = [iv("work", 10 * H, 10 * H + 180, s) for s in "abcd"] + [iv("work", 11 * H, 11 * H + 60, "e"), iv("work", 11 * H + 60, 11 * H + 120, "f")]
        d = summary.day(ivs, [10 * H], 0, DAY)
        self.assertEqual(d["peak"], 4)
        self.assertLess(max(x[0] for x in d["buckets"]), 2)

    def test_sessions_in_progress(self):
        """SUM-1b (#667): a session counts once (its subagents and its waits on a tool, a subagent or a process
        merged), a wait for me never: three sessions in progress at 10:00, then one."""
        ivs = [iv("work", 10 * H, 11 * H, "a"), iv("work", 10 * H, 10.5 * H, "a:agent-1"), iv("delegate", 10 * H, 10.5 * H, "b"),
               iv("work", 10 * H, 10.5 * H, "b:agent-2"), iv("external", 10 * H, 10.5 * H, "c"), iv("human", 10 * H, 11 * H, "d"),
               iv("others", 10 * H, 11 * H, "e")]  # d waits for me, e for a reviewer: neither is in progress
        d = summary.day(ivs, [10 * H], 0, DAY)
        self.assertEqual(d["going_peak"], 3)
        self.assertEqual((d["going_t"], d["going_any"]), (2 * H, H))  # a: 1 h, b: 0.5 h, c: 0.5 h over 1 h
        self.assertEqual(d["peak"], 3)  # agents: a, a's subagent, b's subagent; b's wait on it is not work
        self.assertEqual(d["agent"], 2 * H)

    def test_my_time_is_smooth(self):
        """SUM-1 (#567): a minute more between two prompts never changes my time by more than a minute, and never
        lowers it; a long gap adds at most CREDIT."""
        you = lambda g: sum(y - x for x, y in summary.presence([0, g]))
        prev = you(0)
        for g in range(60, 3 * H, 60):
            now = you(g)
            self.assertTrue(prev <= now <= prev + 60.001, (g, prev, now))
            prev = now
        self.assertAlmostEqual(you(10 * H), 2 * (summary.LEAD + summary.CREDIT))
        self.assertEqual(summary.credit(30), 30)  # a short gap is all mine
        self.assertEqual(summary.presence([]), [])

    def test_waits_only_inside_my_workday(self):
        """SUM-1: a wait outside my first..last prompt is not mine to answer; the response is the median of the waits I
        ended in it, however long (#863: no cap; a question of the night answered in the morning is one);
        #567: the wall time when at least one agent waited, and agent work inside the workday for the wait share."""
        ivs = [iv("human", 2 * H, 12 * H), iv("human", 12 * H, 12 * H + 60), iv("human", 13 * H, 13 * H + 180),
               iv("human", 14 * H, 20 * H), iv("human", 15 * H, 16 * H, "b"), iv("work", 8 * H, 10 * H)]
        d = summary.day(ivs, [9 * H, 13.5 * H, 16 * H], 0, DAY)
        self.assertEqual(d["wait"], 3 * H + 60 + 180 + 2 * H + H)  # 9..12, the two short ones, 14..16, b's 15..16
        self.assertEqual(d["waited"], 3 * H + 60 + 180 + 2 * H)  # b waited while a did: once
        self.assertEqual(d["resp"], (180 + H) / 2)  # 60, 180, b's hour and the 10-hour one that ended in the day
        self.assertEqual(d["in_day"], H)  # the work 8..10 inside 9..16
        self.assertEqual(sum(b[1] for b in d["buckets"][:9 * 6]), 0)  # nothing before 9:00

    def test_a_day_on_their_own(self):
        """SUM-1 (#567): a day with agent work and no prompt of mine is shown: all of it on their own, no workday, no
        waits for me; a day with neither is not."""
        d = summary.day([iv("work", 1 * H, 3 * H), iv("human", 3 * H, 5 * H)], [], 0, DAY)
        self.assertEqual((d["agent"], d["alone"], d["wait"], d["w0"], d["you"]), (2 * H, 2 * H, 0, None, 0))
        self.assertIsNone(summary.day([iv("external", 1 * H, 2 * H)], [], 0, DAY))

    def test_tool_counts_external_does_not(self):
        """SUM-1: agent time is work and tools (ACT-2); a wait for checks is not work."""
        d = summary.day([iv("tool", 10 * H, 11 * H), iv("external", 11 * H, 15 * H)], [10 * H], 0, DAY)
        self.assertEqual(d["agent"], H)

    def test_clipped_to_the_day(self):
        d = summary.day([iv("work", -H, H)], [H / 2], 0, DAY)
        self.assertEqual(d["agent"], H)


class Tasks(unittest.TestCase):
    def test_rows(self):
        """SUM-3: one row per task by agent time; a span counts once, for its first task; no task: a row per session;
        waits count inside my workdays only."""
        ivs = [iv("work", 0, H, "a", ["ABC-1", "ABC-2"]), iv("work", H, 2 * H, "a", ["ABC-1"]), iv("work", 0, H, "b", ["ABC-2"]),
               iv("human", 2 * H, 4 * H, "a", ["ABC-1"]), iv("work", 0, 30, "c"), iv("work", 0, 600, "d")]
        rows = summary.tasks(ivs, [(0, 3 * H)], lambda i: ((i["tasks"] or [None])[0], i["sid"]), 0, DAY)
        self.assertEqual([(r["key"], r["agent"], r["wait"], r["sids"]) for r in rows],
                         [("ABC-1", 2 * H, H, ["a"]), ("ABC-2", H, 0, ["b"]), (None, 600, 0, ["d"])])  # c: under a minute


class Page(unittest.TestCase):
    def test_bounds(self):
        """SUM-5: 2..8 local midnights, each day 22..26 h: a clock change is 23 or 25 h."""
        self.assertEqual(page.bounds_of("0,86400"), [0, 86400])
        self.assertEqual(page.bounds_of("0,82800,169200"), [0, 82800, 169200])  # 23 h, then 24 h
        for bad in ("", "1", "0,3600", "0,86400,x", ",".join(str(i * DAY) for i in range(9)), "86400,0"):
            self.assertIsNone(page.bounds_of(bad), bad)

    def test_session_key(self):
        """SUM-3, M-0: the key it took, else the key that names its work; a key only mentioned never counts."""
        e = SimpleNamespace(title="Review the login", branch="feat/ABC-7-login", first_prompt="Look at ABC-9 too",
                            wrote=[], keys=["SPEC-5", "ABC-9", "ABC-7"])
        self.assertEqual(page.ses_key(e, None), "ABC-7")  # on its branch; SPEC-5 and ABC-9 are only mentioned
        self.assertEqual(page.ses_key(e, ["XYZ-1"]), "XYZ-1")
        self.assertEqual(page.ses_key(e, None, "ABC-9 Review"), "ABC-9")  # its name begins with it
        self.assertIsNone(page.ses_key(None, None))
        bare = SimpleNamespace(title="Chat", branch=None, first_prompt="hello", wrote=[], keys=["SPEC-5"])
        self.assertIsNone(page.ses_key(bare, None))

    def test_a_live_session_waiting_now_is_in_today(self):
        """SUM-1: the page's today: a live session's wait for me still open counts up to now; a closed session's does
        not, and neither does a day before now."""
        now = time.time()
        a = now - 5 * H
        ivs = [{"kind": "work", "start": a, "end": a + H, "sid": s, "tasks": []} for s in ("live", "gone")] + [
            {"kind": "gap", "start": a + H, "end": None, "sid": s, "tasks": [], "open": "human"} for s in ("live", "gone")]

        class Store:
            def __init__(self, path): pass
            def intervals(self, start, end): return ivs
            def events(self, start, end): return [{"kind": "started", "at": x} for x in (a, a + 2.5 * H) if start <= x < end]
            def prs(self, start, end): return {}
            def close(self): pass

        with tempfile.TemporaryDirectory(dir=TMP) as d, patch.object(page.config, "DATA", d), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), \
                patch.object(page.activity, "Store", Store), \
                patch.object(page.agents, "live_sessions", return_value=[{"entry": {"id": "live"}, "name": "L"}]):
            Path(d, "activity.db").touch()
            today = page.view([a - H, now + H], with_tasks=False)["days"][0]
            self.assertAlmostEqual(today["wait"], 4 * H, delta=5)
            self.assertEqual(page.view([a - H, now - 60], with_tasks=False)["days"][0]["wait"], 0)
            # #832: a wait open since before the period counts in it, from my first prompt there (a prompt of another
            # session this morning), in a day as in a week
            self.assertAlmostEqual(page.view([a + 2 * H, now + H], with_tasks=False)["days"][0]["wait"], 2.5 * H, delta=5)
            week = page.view([a - 2 * DAY, a - DAY, a + 2 * H, now + H], with_tasks=False)["days"]
            self.assertAlmostEqual(week[-1]["wait"], 2.5 * H, delta=5)

    def test_only_my_reply_is_a_response_and_my_answer_is_mine(self):
        """#859: a wait the agent left by itself is no response; a wait I ended by answering its question is one, and
        the answer is mine as a prompt is: it counts in my time and ends my workday later (an answer at 18:00 after my
        last prompt at 17:00)."""
        d = summary.day([iv("human", 10 * H, 10.5 * H, by="agent"), iv("human", 11 * H, 11.5 * H)], [9 * H, 12 * H], 0, DAY)
        self.assertEqual(d["resps"], [1800])
        ivs = [dict(iv("human", x, y, by="answer"), whole=(17.5 * H, 18 * H)) for x, y in ((17.5 * H, 17.75 * H), (17.75 * H, 18 * H))]

        class Store:
            def __init__(self, path): pass
            def intervals(self, start, end): return ivs
            def events(self, start, end): return [{"kind": "started", "at": x, "sid": "a"} for x in (9 * H, 17 * H)]
            def prs(self, start, end): return {}
            def close(self): pass

        with tempfile.TemporaryDirectory(dir=TMP) as tmp, patch.object(page.config, "DATA", tmp), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), \
                patch.object(page.activity, "Store", Store), patch.object(page.agents, "live_sessions", return_value=[]):
            Path(tmp, "activity.db").touch()
            day = page.view([0, DAY], with_tasks=False)["days"][0]
        self.assertEqual((day["w1"], day["resp"]), (18 * H, 1800))
        self.assertEqual(day["you"], summary.day([], [9 * H, 17 * H, 18 * H], 0, DAY)["you"], "one answer, once")

    def test_a_day_and_its_week_agree(self):
        """#861: the same journal read day by day and as a week gives each day the same numbers: my prompt at 00:01 cuts
        the credit of Monday's last one (23:50) in Monday's view too; my prompt at Tuesday 23:58 is my time after
        midnight in Wednesday's view too; a wait for me open since Monday 15:00 counts only today (Wednesday), never on
        an earlier day of the week; a recap written at 00:04 of work that stopped at 23:58 is Monday's, in Monday's view
        as in the week's; one of Tuesday's work is Tuesday's, never Monday's."""
        from mycenter.board import recaps
        M = time.mktime((2026, 12, 7, 0, 0, 0, 0, 0, -1))
        T, W = M + DAY, M + 2 * DAY
        now = W + 13 * H
        work = [("s", M + 9 * H, M + 10 * H, "ABC-1"), ("s", M + 23 * H + 50 * 60, M + 23 * H + 58 * 60, "ABC-2"),
                ("s", T + 9 * H, T + 11 * H, "ABC-1")]
        prompts = [M + 9 * H, M + 18 * H, M + 23 * H + 50 * 60, T + 60, T + 9 * H, T + 12 * H, T + 23 * H + 58 * 60,
                   W + 9 * H, W + 12 * H]

        class Store:
            def __init__(self, path): pass
            def intervals(self, start, end):
                out = [{"kind": "work", "start": max(x, start), "end": min(y, end), "sid": sid, "tasks": [k],
                        "whole": (x, y)} for sid, x, y, k in work if x < end and y > start]
                return out + [{"kind": "gap", "start": M + 15 * H, "end": None, "sid": "q", "tasks": [], "open": "human"}]
            def events(self, start, end): return [{"kind": "started", "at": x, "sid": "s"} for x in prompts if start <= x < end]
            def prs(self, start, end): return {}
            def close(self): pass

        feed = [{"sid": "s", "at": T + 240, "done": "Fixed B"}, {"sid": "s", "at": T + 12 * H, "done": "Fixed A again"}]
        with tempfile.TemporaryDirectory(dir=TMP) as tmp, patch.object(page.config, "DATA", tmp), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), \
                patch.object(page.activity, "Store", Store), patch("time.time", return_value=now), \
                patch.object(page.agents, "live_sessions", return_value=[{"entry": {"id": "q"}, "name": "Q"}]), \
                patch.object(page.actions, "load_state", return_value={}), \
                patch.object(recaps, "_load"), patch.object(recaps, "_feed", feed):
            Path(tmp, "activity.db").touch()
            days = [page.view([x, x + DAY]) for x in (M, T, W)]
            week = page.view([M, T, W, W + DAY])
        pick = lambda d: {k: d[k] for k in ("agent", "you", "wait", "w0", "w1", "resp")}
        for i in range(3):
            self.assertEqual(pick(week["days"][i]), pick(days[i]["days"][0]), i)
        self.assertEqual([d["wait"] for d in week["days"][:2]], [0, 0], "an open wait counts only today")
        self.assertGreater(days[2]["days"][0]["wait"], 0)
        done = lambda v: {r["key"]: r["done"] for r in v["tasks"]}
        self.assertEqual((done(days[0]).get("ABC-2"), done(week).get("ABC-2")), ("Fixed B", "Fixed B"))
        self.assertEqual((done(days[0]).get("ABC-1"), done(days[1]).get("ABC-1")), (None, "Fixed A again"), "Tuesday's work, Tuesday's")

    def test_the_period_before_is_cut_as_today_is_at_now(self):
        """#861, SUM-6: yesterday cut at the hour today has reached is read as today: a wait for me going on at the cut
        is open there: it stretches the workday to the cut and is no response yet; the same morning gives the same
        share both days."""
        Y = time.mktime((2026, 12, 7, 0, 0, 0, 0, 0, -1))
        D = Y + DAY
        now = D + 10 * H
        def store_for(base, end_of_wait):
            class Store:
                def __init__(self, path): pass
                def intervals(self, start, end):
                    w = [{"kind": "work", "start": base + 9 * H, "end": base + 9 * H + 600, "sid": "s", "tasks": [], "whole": (base + 9 * H, base + 9 * H + 600)}]
                    x, y = base + 9 * H + 600, end_of_wait
                    if y is None:
                        w.append({"kind": "gap", "start": x, "end": None, "sid": "s", "tasks": [], "open": "human"})
                    elif x < end:
                        w.append({"kind": "human", "start": x, "end": min(y, end), "sid": "s", "tasks": [], "whole": (x, y), "by": "prompt"})
                    return [i for i in w if i["start"] < end]
                def events(self, start, end): return [{"kind": "started", "at": t, "sid": "s"} for t in (base + 9 * H, base + 11 * H) if start <= t < end]
                def prs(self, start, end): return {}
                def close(self): pass
            return Store
        with tempfile.TemporaryDirectory(dir=TMP) as tmp, patch.object(page.config, "DATA", tmp), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), patch("time.time", return_value=now), \
                patch.object(page.agents, "live_sessions", return_value=[{"entry": {"id": "s"}, "name": "S"}]):
            Path(tmp, "activity.db").touch()
            with patch.object(page.activity, "Store", store_for(D, None)):
                today = page.view([D, D + DAY], with_tasks=False)["days"][0]
            with patch.object(page.activity, "Store", store_for(Y, Y + 11 * H)):
                before = page.view([Y, Y + DAY], cut=Y + 10 * H, with_tasks=False)["days"][0]
        share = lambda d: d["wait"] / (d["in_day"] + d["wait"])
        self.assertEqual((before["w1"], before["resp"]), (Y + 10 * H, None))
        self.assertAlmostEqual(share(before), share(today), places=2)

    def test_the_periods_numbers_are_the_servers(self):
        """SUM-2 (#863): the totals over the days I worked: the lever (none without a prompt of mine, never ×0), parallel
        over the steps an agent worked, the wait share inside my workdays, the peak; the two hours waited most, cut to
        the slots that held a wait."""
        b = [[0, 0, 0] for _ in range(144)]
        for j in range(60, 66):
            b[j][1] = 2
        days = [{"agent": 7200, "you": 3600, "wait": 600, "alone": 1800, "in_day": 3000, "waited": 300, "busy": 3600,
                 "peak": 2, "buckets": b, "process": 60, "others": 0},
                None,
                {"agent": 3600, "you": 0, "wait": 0, "alone": 3600, "in_day": 0, "waited": 0, "busy": 1800, "peak": 2,
                 "buckets": [[0, 0, 0] for _ in range(144)], "process": 0, "others": 120}]
        T = summary.totals(days, 60, {"sec": 600, "key": "ABC-1"})
        self.assertEqual((T["lever"], T["parallel"], T["peak"], T["resp"], T["wait"], T["alone"], T["share"], T["waited"]),
                         (3, 2, 2, 60, 600, 5400, round(600 / 3600, 4), 300))
        self.assertEqual((T["process"], T["others"], T["longest"]), (60, 120, {"sec": 600, "key": "ABC-1"}))
        self.assertEqual(T["worst"], {"day": 0, "from": 60, "to": 66})
        self.assertIsNone(summary.totals([days[2]])["lever"], "no prompt of mine: no lever")
        one = [[0, 0, 0] for _ in range(144)]
        one[72][1] = 1
        self.assertEqual(summary.worst([None, {"buckets": one}]), {"day": 1, "from": 72, "to": 73}, "12:00-12:10, not 10:10-12:10")
        self.assertIsNone(summary.worst([days[2]]))

    def test_the_other_waits_and_the_longest(self):
        """SUM-8 (#863): waits on a process and on others count inside my workday, as mine do; a live session's open one
        counts up to now today, inside my workday too; the longest wait I ended is named with its task; a wait of the night answered in the
        morning is a response too (no cap)."""
        d = summary.day([iv("external", 8 * H, 10 * H), iv("others", 11 * H, 12 * H), iv("external", 18 * H, 19 * H)],
                        [9 * H, 17 * H], 0, DAY)
        self.assertEqual((d["process"], d["others"]), (H, H))
        M = time.mktime((2026, 12, 7, 0, 0, 0, 0, 0, -1))
        now = M + 12 * H

        class Store:
            def __init__(self, path): pass
            def intervals(self, start, end):
                return [dict(iv("human", M - 2 * H, M + 9 * H, "s", ["ABC-7"]), whole=(M - 2 * H, M + 9 * H)),
                        dict(iv("human", M + 10 * H, M + 10.5 * H, "s", ["ABC-8"]), whole=(M + 10 * H, M + 10.5 * H)),
                        {"kind": "gap", "start": M + 11 * H, "end": None, "sid": "s", "tasks": [], "open": "external"}]
            def events(self, start, end): return [{"kind": "started", "at": x, "sid": "s"} for x in (M + 9 * H, M + 10.5 * H, M + 11.5 * H) if start <= x < end]
            def prs(self, start, end): return {}
            def close(self): pass

        with tempfile.TemporaryDirectory(dir=TMP) as tmp, patch.object(page.config, "DATA", tmp), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), \
                patch.object(page.activity, "Store", Store), patch("time.time", return_value=now), \
                patch.object(page.agents, "live_sessions", return_value=[{"entry": {"id": "s"}, "name": "S"}]), \
                patch.object(page.actions, "load_state", return_value={}):
            Path(tmp, "activity.db").touch()
            T = page.view([M, M + DAY], with_tasks=False)["total"]
        self.assertEqual(T["longest"], {"sec": 11 * H, "key": "ABC-7", "sid": "s"})
        self.assertEqual(T["resp"], round((11 * H + 0.5 * H) / 2))
        self.assertEqual(T["process"], 0.5 * H, "open since 11:00, counted up to now inside my workday (my last prompt 11:30)")

    def test_each_task_gets_its_own_recap(self):
        """#834: a session that worked on ABC-1, then on ABC-2: each row gets the recap of its own task (written after
        its work stopped), never the other's; a recap told again the next day (REC-4 keeps one entry) still holds the day
        it was first told; one before any work of the session is no task's."""
        from mycenter.board import recaps
        ivs = [{"kind": "work", "start": 0, "end": 100, "sid": "s", "tasks": ["ABC-1"]},
               {"kind": "work", "start": 200, "end": 300, "sid": "s", "tasks": ["ABC-2"]}]
        key_of = lambda i: (i["tasks"][0], i["sid"])
        ends = summary.work_ends(ivs, key_of, 0, DAY)
        self.assertEqual(ends, {"s": {"ABC-1": [100], "ABC-2": [300]}})
        self.assertEqual([summary.owner(ends["s"], t) for t in (50, 110, 250, 310)], [None, "ABC-1", "ABC-1", "ABC-2"])
        feed = [{"sid": "s", "at": 30, "done": "Nothing yet"}, {"sid": "s", "at": 110, "done": "Fixed A"},
                {"sid": "s", "at": 310, "done": "Fixed B"}]
        with patch.object(recaps, "_load"), patch.object(recaps, "_feed", feed):
            self.assertEqual(page._done("s", 0, DAY, "ABC-1", ends["s"])[0], "Fixed A")
            self.assertEqual(page._done("s", 0, DAY, "ABC-2", ends["s"])[0], "Fixed B")
            self.assertIsNone(page._done("s", 0, DAY, "ABC-3", ends["s"])[0])
        told_again = [{"sid": "s", "at": DAY + 500, "since": 110, "done": "Fixed A"}]  # the same step, retold the next day
        with patch.object(recaps, "_load"), patch.object(recaps, "_feed", told_again):
            self.assertEqual(page._done("s", 0, DAY, "ABC-1", {"ABC-1": [100]})[0], "Fixed A", "yesterday keeps it")
            # #853: B worked on after A's recap, the recap told again the next day: still A's, never B's; nor today's
            both = {"ABC-1": [100], "ABC-2": [300]}
            self.assertEqual(page._done("s", 0, DAY, "ABC-1", both)[0], "Fixed A")
            self.assertIsNone(page._done("s", 0, DAY, "ABC-2", both)[0])
            self.assertIsNone(page._done("s", DAY, 2 * DAY, "ABC-1", {"ABC-1": [DAY + 400]})[0], "a step of yesterday")

    @unittest.skipUnless(hasattr(time, "tzset"), "the clock's zone is set with tzset")
    def test_the_strip_is_the_local_clock_when_the_clocks_change(self):
        """#834: a strip's slot is a slot of the local clock: on 2026-03-29 in Berlin (23 hours) work at 06:00 is in the
        06:00 slot, not in 05:00's; on 2026-10-25 (25 hours) 23:00 is 23:00; every day has 24 hours of slots."""
        import os
        old = os.environ.get("TZ")
        os.environ["TZ"] = "Europe/Berlin"
        time.tzset()
        try:
            for date, n in (((2026, 3, 29), 23), ((2026, 10, 25), 25)):
                a = time.mktime(date + (0, 0, 0, 0, 0, -1))
                b = time.mktime(tuple(time.localtime(a + 30 * H))[:3] + (0, 0, 0, 0, 0, -1))
                self.assertEqual(round((b - a) / H), n)
                for hh in (6, 23):
                    at = time.mktime(date + (hh, 0, 0, 0, 0, -1))
                    d = summary.day([{"kind": "work", "start": at, "end": at + 600, "sid": "s"}], [at], a, b)
                    self.assertEqual(len(d["buckets"]), 144)
                    self.assertEqual([j for j, v in enumerate(d["buckets"]) if v[0]], [hh * 6], (date, hh))
        finally:
            if old is None:
                os.environ.pop("TZ")
            else:
                os.environ["TZ"] = old
            time.tzset()

    def test_a_wait_is_one_response_whatever_cuts_it(self):
        """#836: a wait a task link cut in two (10:00-10:10, 10:10-10:30) is one response of 30 minutes, not two of 10
        and 20; one across midnight (23:55-00:10) is one of 15 minutes, in the day it ended, whichever period asks."""
        whole = lambda k, a, b, w: dict(iv(k, a, b), whole=w)
        split = [whole("human", 10 * H, 10 * H + 600, (10 * H, 10.5 * H)), whole("human", 10 * H + 600, 10.5 * H, (10 * H, 10.5 * H))]
        d = summary.day(split, [9 * H, 11 * H], 0, DAY)
        self.assertEqual(d["resps"], [1800])
        night = (DAY - 300, DAY + 600)
        day1 = summary.day([whole("human", DAY - 300, DAY, night)], [DAY - 3600, DAY - 60], 0, DAY)
        day2 = summary.day([whole("human", DAY, DAY + 600, night)], [DAY + 60, DAY + 3600], DAY, 2 * DAY)
        self.assertEqual((day1["resps"], day2["resps"]), ([], [900]))

    def test_no_journal(self):
        """SUM-5: activity_days 0: the page says the journal is off."""
        with tempfile.TemporaryDirectory(dir=TMP) as d, patch.object(page.config, "DATA", d), \
                patch.object(page.config, "get", return_value={"activity_days": 0}):
            self.assertEqual(page.view([0, DAY]), {"off": True, "days": [], "tasks": []})
            self.assertFalse(Path(d, "activity.db").exists())

    def test_previous_period_up_to_now(self):
        """SUM-6 (#568): the period before, cut at the hour this one has reached: a day after the cut is left out, the
        day it falls in ends at it; only the days, no task rows. A cut outside the range is none."""
        ivs = [iv("work", 5 * H, 7 * H), iv("work", DAY + 10 * H, DAY + 12 * H, "b", ["T-1"])]
        evs = [{"kind": "started", "at": 5 * H}, {"kind": "started", "at": DAY + 10 * H}]

        class Store:
            def __init__(self, path): pass
            def intervals(self, start, end): return [i for i in ivs if i["start"] < end and i["end"] > start]
            def events(self, start, end): return [e for e in evs if start <= e["at"] < end]
            def prs(self, start, end): return {}
            def close(self): pass

        with tempfile.TemporaryDirectory(dir=TMP) as d, patch.object(page.config, "DATA", d), \
                patch.object(page.config, "get", return_value={"activity_days": 90}), \
                patch.object(page.activity, "Store", Store):
            Path(d, "activity.db").touch()
            full = page.view([0, DAY, 2 * DAY])
            self.assertEqual([x["agent"] for x in full["days"]], [2 * H, 2 * H])
            self.assertEqual((len(full["tasks"]), full["worked"]), (2, 1))  # SUM-7: a session row is no task worked on, in both lines
            # SUM-2 (#794): the period's response is the server's answer; the days' lists of responses stay on the server
            self.assertIn("resp", full)
            self.assertIn("resp", page.view([0, DAY, 2 * DAY], DAY + 11 * H, False))
            self.assertFalse(any("resps" in x for x in full["days"] if x))
            part = page.view([0, DAY, 2 * DAY], DAY + 11 * H, False)
            self.assertEqual(([x["agent"] for x in part["days"]], part["tasks"]), ([2 * H, H], []))
            self.assertEqual([x["agent"] for x in page.view([0, DAY, 2 * DAY], 6 * H, False)["days"]], [H])
        self.assertEqual(page.cut_of("100", [0, DAY]), 100)
        for bad in (None, "x", "0", str(DAY + 1)):
            self.assertIsNone(page.cut_of(bad, [0, DAY]), bad)



class Period(unittest.TestCase):
    def test_the_usual_response_over_a_period(self):
        """SUM-2 (#794): the period's median of every response, not the median of the days' medians: nine one-minute
        answers on Monday and one of an hour on Tuesday is a minute; an even count takes the middle two's mean."""
        mon = {"resps": [60] * 9, "resp": 60}
        tue = {"resps": [3600], "resp": 3600}
        self.assertEqual(summary.resp_of([mon, tue, None]), 60)
        self.assertEqual(summary.resp_of([{"resps": [60, 120]}, {"resps": [600, 3000]}]), 360)
        self.assertIsNone(summary.resp_of([None, {"resps": []}]))

    def test_the_foot_says_how_my_time_is_counted(self):
        """SUM-1 (#795): the Summary's foot says how my time is estimated as the server counts it (LEAD before each
        message, up to CREDIT after it), in every language; never the old "within 20 minutes, one visit"."""
        import os, re
        src = open(os.path.join(os.path.dirname(__file__), "..", "static", "js", "i18n.js"), encoding="utf-8").read()
        feet = re.findall(r'sumFoot: "([^"]*)"', src)
        self.assertEqual(len(feet), 4)
        for f in feet:
            nums = re.findall(r"\b\d+\b", f)
            self.assertEqual(nums, [str(summary.LEAD // 60), str(summary.CREDIT // 60)], f)


if __name__ == "__main__":
    unittest.main()

