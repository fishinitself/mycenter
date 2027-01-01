"""One place decides which sessions work on an object (sessions/fit.py, W-1, M-1, M-2)."""
import ast, os, re, sys, unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from unittest import mock  # noqa: E402
from mycenter.board import asks  # noqa: E402
from mycenter.sessions import fit  # noqa: E402
from test_sources import code_files  # noqa: E402


def entry(sid, ts, title="", keys=(), branch=None):
    return SimpleNamespace(id=sid, last_ts=ts, title=title, ai_title=None, branch=branch, first_prompt="", keys=list(keys), color=None)


class ForKey(unittest.TestCase):
    def test_order_and_mentions(self):  # W-1 live first, then the object's own; W-2 a mention does not pick; W-5 a linked session does
        es = [entry("old", "2026-01-01", "ABC-1 fix"), entry("new", "2026-02-01", "ABC-1 more"), entry("live", "2025-01-01", "ABC-1"),
              entry("talks", "2026-03-01", "other", keys=["ABC-1"]), entry("linked", "2024-01-01"), entry("none", "2026-04-01")]
        strong, mention = fit.for_key("ABC-1", es, {"live": {"name": "ABC-1"}}, {"linked"})
        self.assertEqual([s["sid"] for s in strong], ["live", "linked", "new", "old"])  # live first, then linked, then the most recent
        self.assertEqual([s["sid"] for s in mention], ["talks"])

    def test_its_own_session_first(self):  # W-1: a session named after the key goes before one that only wrote to it
        own = entry("own", "2026-01-01 10:00", "PAY-405 Idempotency keys")
        release = entry("release", "2026-01-01 11:00", "PAY-430 Release 3.2")
        release.wrote = ["PAY-405", "PAY-412"]
        strong, _ = fit.for_key("PAY-405", [own, release], {"own": {"name": "PAY-405 Idempotency keys"}, "release": {"name": "PAY-430 Release 3.2"}}, set())
        self.assertEqual([(s["sid"], s["rank"]) for s in strong], [("own", 2), ("release", 1)])

    def test_prs_newest_first(self):  # CARD-9: a steady order, by number, not by when the text named them
        named = ["https://github.com/o/r/pull/27", "https://github.com/o/r/pull/24", "https://github.com/o/r/pull/30"]
        objs = fit.roles("s", [], [], [], {}, [{"url": "https://github.com/o/r/pull/28"}], named, {})
        self.assertEqual([o["ref"].rsplit("/", 1)[1] for o in objs if o["kind"] == "pr"], ["30", "28", "27", "24"])

    def test_an_open_prs_state_is_asked_again_soon(self):  # CARD-9: merged minutes after, it is not shown open for an hour
        from mycenter.sources import titles
        self.assertEqual(titles._ttl("pr:u", {"state": "OPEN"}), titles.OPEN_TTL)
        self.assertEqual(titles._ttl("pr:u", {"state": "MERGED"}), titles.TTL)
        self.assertEqual(titles._ttl("ABC-1", {"title": "t"}), titles.TTL)
        self.assertEqual(titles._ttl("pr:u", {"failed": True}), titles.RETRY)

    def test_the_whole_key(self):
        es = [entry("longer", "2026-01-01", "ABC-12 other"), entry("prefixed", "2026-01-01", "XABC-1"),
              entry("branch", "2026-01-01", branch="fix/ABC-1-retry"), entry("lower", "2026-01-01", "abc-1 fix")]
        strong, _ = fit.for_key("ABC-1", es, {}, set())
        self.assertEqual([s["sid"] for s in strong], ["branch"])


def session_items(src):
    """Where Python code builds a session item: a dict with the keys "sid" and "live", in any order or form."""
    out = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Dict) and {"sid", "live"} <= {k.value for k in n.keys if isinstance(k, ast.Constant)}:
            out.append(n.lineno)
        elif isinstance(n, ast.Call) and getattr(n.func, "id", None) == "dict" and {"sid", "live"} <= {k.arg for k in n.keywords}:
            out.append(n.lineno)
    return out


def js_code(src):
    """The script with comments and the insides of strings blanked (positions kept): braces and names are code only."""
    out, i, n = list(src), 0, len(src)
    while i < n:
        c, d = src[i], src[i + 1] if i + 1 < n else ""
        if c == "/" and d in "/*":
            j = src.find("\n" if d == "/" else "*/", i + 2)
            j = n if j < 0 else j + (0 if d == "/" else 2)
            out[i:j] = " " * (j - i)
            i = j
        elif c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out[i + 1:j] = " " * (j - i - 1)
            i = j + 1
        else:
            i += 1
    return "".join(out)


def resume_calls(src):
    """[(the top-level function it is in, a fork)] for each "/api/resume" string in a script."""
    code, out = js_code(src), []
    tops, depth, start = [], 0, None  # top-level functions: (name, start, end)
    for i, c in enumerate(code):
        if depth == 0 and start is None:
            m = re.match(r"(?:async\s+)?function\s+(\w+)|(?:const|let)\s+(\w+)\s*=", code[i:i + 80])
            if m and (i == 0 or code[i - 1] == "\n"):
                start = (m.group(1) or m.group(2), i)
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0 and start:
                tops.append((start[0], start[1], i))
                start = None
    for m in re.finditer(r'"/api/resume"', src):
        if code[m.start()] != '"' or code[m.start() + 1] != " ":  # inside a comment, or not this string
            continue
        k, par = m.end(), 1  # the rest of the call's arguments
        while k < len(code) and par:
            par += {"(": 1, ")": -1}.get(code[k], 0)
            k += 1
        fn = next((name for name, a, b in tops if a <= m.start() <= b), None)
        out.append((fn, bool(re.search(r"\bfork\s*:", code[m.end():k]))))
    return out


class OnePlace(unittest.TestCase):
    """ARCH-6: which sessions work on an object is decided in sessions/fit.py only; the page resumes in openSession()."""
    def test_nobody_else_builds_session_items(self):
        # a session item for an object is {"sid": ..., "live": ...}; only fit.py makes them
        bad = [(f, session_items(open(path, encoding="utf-8").read())) for f, path in code_files() if f != "fit.py"]
        self.assertEqual([b for b in bad if b[1]], [], "ask mycenter/sessions/fit.py which sessions work on an object")

    def test_the_page_opens_them_in_one_place(self):
        # go to a live session or resume a closed one: only openSession() in static/js/sessions.js does it (a fork is
        # another session, W-9)
        js = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "js")
        calls = {f: resume_calls(open(os.path.join(js, f), encoding="utf-8").read()) for f in os.listdir(js) if f.endswith(".js")}
        self.assertEqual([(f, fn) for f, cs in calls.items() for fn, fork in cs if not fork], [("sessions.js", "openSession")],
                         "use openSession()")

    def test_the_guards_catch_a_break(self):
        self.assertEqual(session_items('x = {"live": a, "name": n, "sid": s}\ny = dict(sid=s, live=False)\nz = {"sid": 1}'), [1, 2])
        src = """// api("/api/resume", {sid: 1}) in a comment
function openSession(s) { if (s.live) { return 1; } return opApi("/api/resume", {sid: s.sid}, {k: "}"}); }
const other = () => { const t = "{"; return api(
  "/api/resume", {sid: x}); };
function fork(e) { opApi("/api/resume", {sid: e.id, fork: true}); }
"""
        self.assertEqual(resume_calls(src), [("openSession", False), ("other", False), ("fork", True)])


class CardRoles(unittest.TestCase):
    """CARD-7: the server decides each object's one role for a card (fit.roles); the page only draws it."""
    PR1, PR2, PR3, PR4 = (f"https://github.com/o/r/pull/{i}" for i in range(1, 5))

    def roles(self, **kw):
        a = dict(sid="me", keys=[], linked=[], hidden=[], own={}, branch_prs=[], prs=[], by_url={})
        a.update(kw)
        return {o["ref"]: (o["role"], (o["owner"] or {}).get("sid")) for o in fit.roles(**a)}

    def test_tasks(self):
        own = {"ABC-2": {"sid": "x", "live": True, "name": "x"}, "ABC-3": {"sid": "y", "live": False, "name": "y"},
               "ABC-1": {"sid": "z", "live": False, "name": "z"}, "ABC-5": {"sid": "me", "live": True, "name": "me"}}
        r = self.roles(keys=["ABC-2", "ABC-3", "ABC-4", "ABC-5", "ABC-1"], linked=["ABC-1", "ABC-6"], hidden=["ABC-4", "ABC-6"], own=own)
        self.assertEqual(r, {"ABC-1": ("own", None),       # linked by hand: own; an earlier closed session is no other owner
                             "ABC-6": ("own", None),       # linked, hidden earlier as a mention: own wins
                             "ABC-2": ("owned", "x"), "ABC-3": ("owned", "y"),
                             "ABC-4": ("hidden", None),
                             "ABC-5": ("mention", None)})  # its "own session" is this one
        self.assertEqual([o["ref"] for o in fit.roles("me", ["ABC-2"], ["ABC-1"], [], {}, [], [], {})], ["ABC-1", "ABC-2"])  # linked first

    def test_a_task_the_session_is_named_after_is_its_own(self):  # M-1 via CARD-7: name, branch, first prompt
        names = fit.named("ABC-1 login", None, "feat/ABC-2-x", "https://jira.example.com/browse/ABC-3 fix it, like ABC-4")
        r = self.roles(keys=["ABC-1", "ABC-2", "ABC-3", "ABC-12", "ABC-4"], hidden=["ABC-2"], names=names)
        self.assertEqual(r, {"ABC-1": ("own", None), "ABC-2": ("own", None), "ABC-3": ("own", None),
                             "ABC-12": ("mention", None), "ABC-4": ("mention", None)})  # ABC-1 is not ABC-12; ABC-4 is further on
        self.assertEqual(self.roles(keys=["ABC-3"], names=fit.named(None, None, None, "  [ABC-3]: fix"))["ABC-3"], ("own", None))
        o = fit.roles("me", ["ABC-1"], ["ABC-5"], [], {}, [], [], {}, names)
        self.assertEqual([(x["ref"], x["linked"]) for x in o], [("ABC-5", True), ("ABC-1", False)])  # only a link by hand is unlinked
        late = fit.named(None, None, None, "in addition to ABC-6, a question")
        self.assertEqual(self.roles(keys=["ABC-6"], names=late), {"ABC-6": ("mention", None)})  # the first word of the first prompt only

    def test_a_linked_task_another_live_session_has_too(self):
        r = self.roles(keys=["ABC-1"], linked=["ABC-1"], own={"ABC-1": {"sid": "x", "live": True, "name": "x"}})
        self.assertEqual(r, {"ABC-1": ("own", "x")})

    def test_pull_requests(self):
        by_url = {self.PR2: {"card_of": "me", "sessions": [{"sid": "me", "live": True}]},
                  self.PR3: {"card_of": "x", "sessions": [{"sid": "me", "live": True}, {"sid": "x", "live": True, "name": "X"}]},
                  self.PR4: {"card_of": None, "sessions": []}}
        r = self.roles(branch_prs=[{"url": self.PR1, "label": "r#1", "state": "MERGED"}], prs=[self.PR2, self.PR3, self.PR4, self.PR1], by_url=by_url)
        self.assertEqual(r, {self.PR1: ("own", None),   # its branch's
                             self.PR2: ("own", None),   # the board gives it to this card (M-1)
                             self.PR3: ("owned", "x"), self.PR4: ("mention", None)})
        self.assertEqual(self.roles(prs=[self.PR4], hidden=[self.PR4])[self.PR4], ("hidden", None))
        first = fit.roles("me", [], [], [], {}, [{"url": self.PR1, "label": "r#1", "state": "MERGED"}], [self.PR1], {})
        self.assertEqual([(o["label"], o["state"]) for o in first], [("r#1", "MERGED")])  # the branch's comes once, with its state


class CardTree(unittest.TestCase):
    """CARD-8: a live card's objects as a tree: own tasks, the branch under its task, the branch's PRs and chains under
    it, own objects of no task as roots; then the groups."""
    PR1, PR2, PR3 = (f"https://github.com/o/r/pull/{i}" for i in range(1, 4))
    TC = "https://tc.example.com"

    def chain(self, root_id, ids):
        ms = [{"id": i, "url": f"{self.TC}/build/{i}"} for i in ids]
        return {"root": ms[0] | {"id": root_id}, "members": ms, "count": len(ms), "chain_url": f"{self.TC}/build/{root_id}?buildTab=dependencies"}

    def shape(self, ns):
        return [(n["kind"], n["ref"], self.shape(n["children"])) for n in ns]

    def test_the_tree(self):
        objs = [{"kind": "task", "ref": "ABC-1", "role": "own", "linked": True}, {"kind": "task", "ref": "ABC-2", "role": "own", "linked": False},
                {"kind": "task", "ref": "ABC-3", "role": "mention"}, {"kind": "task", "ref": "ABC-4", "role": "owned"},
                {"kind": "task", "ref": "ABC-5", "role": "hidden"},
                {"kind": "pr", "ref": self.PR1, "role": "own"}, {"kind": "pr", "ref": self.PR2, "role": "own"}, {"kind": "pr", "ref": self.PR3, "role": "mention"}]
        lk = {"prs": [{"url": self.PR1}], "tc": [self.chain(10, [10, 11]), self.chain(20, [20])], "branch_url": "u", "repo": "r"}
        texts = [f"{self.TC}/build/11", f"{self.TC}/build/99", f"{self.TC}/build/20"]
        t = fit.tree(objs, "feat/ABC-2-login", lk, texts)
        branch = ("branch", "feat/ABC-2-login", [("pr", self.PR1, []), ("chain", f"{self.TC}/build/10?buildTab=dependencies", []), ("chain", f"{self.TC}/build/20", [])])
        self.assertEqual(self.shape(t["roots"]), [("task", "ABC-1", []), ("task", "ABC-2", [branch]),  # the branch under the task it names
                                                  ("pr", self.PR2, [])])  # a carried PR of no branch: a root of its own
        self.assertEqual({k: [n["ref"] for n in v] for k, v in t["groups"].items()},
                         {"owned": ["ABC-4"], "mention": ["ABC-3", self.PR3, f"{self.TC}/build/99"], "hidden": ["ABC-5"]})  # a build only in text: a mention
        self.assertEqual([n["i"] for n in t["roots"]], [0, 1, 6])  # today's order kept

    def test_where_the_branch_goes(self):
        linked = [{"kind": "task", "ref": "ABC-2", "role": "own", "linked": False}, {"kind": "task", "ref": "ABC-1", "role": "own", "linked": True}]
        self.assertEqual(self.shape(fit.tree(linked, "fix/login", {}, [])["roots"])[1], ("task", "ABC-1", [("branch", "fix/login", [])]))  # the task linked by hand
        named = [{"kind": "task", "ref": "ABC-2", "role": "own", "linked": False}]
        self.assertEqual(self.shape(fit.tree(named, "fix/login", {}, [])["roots"]), [("task", "ABC-2", []), ("branch", "fix/login", [])])  # no task takes it: a root
        self.assertEqual(fit.tree(named, "main", {}, [])["roots"][1:], [])  # no node for master or main


class NodeTitles(unittest.TestCase):
    """CARD-23: a node carries its object's title: an issue's from its Jira, a PR's from the board's list or its
    branch's lookup; one not known yet has none."""

    def test_titles(self):
        pr1, pr2, pr3 = (f"https://github.com/o/r/pull/{i}" for i in (1, 2, 3))
        tree = {"roots": [{"kind": "task", "ref": "ABC-1", "children": [{"kind": "branch", "ref": "b", "children": [{"kind": "pr", "ref": pr1, "children": []}]}]}],
                "groups": {"owned": [], "mention": [{"kind": "task", "ref": "ABC-2", "children": []}, {"kind": "pr", "ref": pr2, "children": []},
                                                    {"kind": "pr", "ref": pr3, "children": []}, {"kind": "task", "ref": "ABC-3", "children": []}], "hidden": []}}
        self.assertEqual(fit.task_refs(tree), ["ABC-1", "ABC-2", "ABC-3"])
        issues = {"ABC-1": {"title": "Login", "status": "Open", "done": False}, "ABC-2": {"title": "Old", "status": "Closed", "done": True}}
        t = fit.titled(tree, issues, {pr2: {"title": "From the list"}}, [{"url": pr1, "title": "From the branch"}])
        root = t["roots"][0]
        self.assertEqual((root["title"], root["status"], root["done"]), ("Login", "Open", False))
        self.assertEqual(root["children"][0]["children"][0]["title"], "From the branch")
        self.assertEqual([(n["ref"], n.get("title"), n.get("done")) for n in t["groups"]["mention"]],
                         [("ABC-2", "Old", True), (pr2, "From the list", None), (pr3, None, None), ("ABC-3", None, None)])


    def test_a_pr_not_on_the_list_by_its_link(self):  # CARD-23: a merged PR's title and how it ended, from its link
        pr1, pr2 = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2"
        tree = {"roots": [{"kind": "pr", "ref": pr1, "children": []}, {"kind": "pr", "ref": pr2, "state": "OPEN", "children": []}],
                "groups": {"owned": [], "mention": [], "hidden": []}}
        self.assertEqual(fit.pr_refs(tree), [pr1, pr2])
        t = fit.titled(tree, {}, {}, [], {pr1: {"title": "Merged one", "state": "MERGED"}, pr2: {"title": "Kept", "state": "MERGED"}})
        self.assertEqual([(n.get("title"), n.get("state")) for n in t["roots"]], [("Merged one", "MERGED"), ("Kept", "OPEN")])
        t = fit.titled({"roots": [{"kind": "pr", "ref": pr1, "children": []}], "groups": {}}, {}, {pr1: {"title": "Open"}}, [], {pr1: {"title": "x", "state": "MERGED"}})
        self.assertEqual((t["roots"][0]["title"], t["roots"][0].get("state")), ("Open", None))  # the board's list wins


    def test_finished_roots_fold_into_done(self):  # CARD-8: two or more finished roots go to the "done" group, first
        prs = [f"https://github.com/o/r/pull/{i}" for i in (1, 2, 3)]
        mk = lambda: {"roots": [{"kind": "task", "ref": "ABC-1", "children": []}, *({"kind": "pr", "ref": u, "children": []} for u in prs)],
                      "groups": {"owned": [], "mention": [], "hidden": []}}
        ended = {prs[0]: {"title": "a", "state": "MERGED"}, prs[1]: {"title": "b", "state": "DECLINED"}}
        t = fit.titled(mk(), {"ABC-1": {"title": "Open one", "status": "Open", "done": False}}, {}, [], ended)
        self.assertEqual([n["ref"] for n in t["roots"]], ["ABC-1", prs[2]])
        self.assertEqual([n["ref"] for n in t["groups"]["done"]], prs[:2])
        self.assertEqual(list(t["groups"])[0], "done")
        one = fit.titled(mk(), {}, {}, [], {prs[0]: {"title": "a", "state": "MERGED"}})  # one finished root stays where it is
        self.assertEqual(len(one["roots"]), 4)
        self.assertNotIn("done", one["groups"])

    def test_every_finished_node_says_so(self):  # M-0n (#627 J): the server marks done; no view reads a PR's state again
        pr = "https://github.com/o/r/pull/9"
        tree = {"roots": [{"kind": "task", "ref": "ABC-1", "children": [{"kind": "pr", "ref": pr, "children": []}]}],
                "groups": {"owned": [], "mention": [{"kind": "pr", "ref": pr + "0", "state": "OPEN", "children": []}], "hidden": []}}
        t = fit.titled(tree, {"ABC-1": {"title": "One", "status": "Open", "done": False}}, {}, [], {pr: {"title": "x", "state": "MERGED"}})
        self.assertTrue(t["roots"][0]["children"][0].get("done"))
        self.assertFalse(t["roots"][0].get("done"))
        self.assertFalse(t["groups"]["mention"][0].get("done"))

    def test_an_issue_its_tracker_has_not(self):  # CARD-23: "not in the tracker", not a title still to come
        tree = {"roots": [], "groups": {"owned": [], "mention": [{"kind": "task", "ref": "ABC-1", "children": []},
                                                                  {"kind": "task", "ref": "ABC-2", "children": []}], "hidden": []}}
        t = fit.titled(tree, {}, {}, [], {}, {"ABC-1"})
        self.assertEqual([(n["ref"], n.get("missing")) for n in t["groups"]["mention"]], [("ABC-1", True), ("ABC-2", None)])


class MadePrs(unittest.TestCase):
    """CARD-7 (M-1): a pull request the session created is its own, whatever its branch: a session on main makes its
    pull requests from other worktrees."""

    def test_made(self):
        b1, m1, m2 = "https://github.com/o/r/pull/1", "https://github.com/o/r/pull/2", "https://github.com/o/r/pull/3"
        made = fit.made_prs([{"url": b1, "title": "t"}], [m1, b1, m2, m1])
        self.assertEqual(made, [{"url": b1, "title": "t"}, {"url": m1}, {"url": m2}])
        self.assertEqual(fit.made_prs(None, None), [])
        self.assertEqual(fit.made_prs([], [m1, m2], keep={m2}), [{"url": m2}])  # a live session: only those still in view
        r = {o["ref"]: o["role"] for o in fit.roles("me", [], [], [], {}, made, [m1, b1, "https://github.com/o/r/pull/9"], {})}
        self.assertEqual(r, {b1: "own", m1: "own", m2: "own", "https://github.com/o/r/pull/9": "mention"})


class AskRoute(unittest.TestCase):
    """W-1: the text goes to the session the user picked, else to the best one; "new" leaves it to the caller."""
    S = [{"sid": "a", "live": True, "tty": "/dev/ttys1"}, {"sid": "b", "live": True, "tty": "/dev/ttys2"}]

    def route(self, sid):
        with mock.patch.object(asks.actions, "enqueue") as q, mock.patch.object(asks.actions, "focus"):
            r = asks.ask_route(self.S, "text", sid, row="row:1")
        if r:  # ASG-1: the hand-over is an assignment of the row, queued until it is typed in
            a = r.pop("assignment")
            self.assertEqual((a["sid"], a["rows"], a["state"], a["path"]), (r["sid"], ["row:1"], "queued", "tab"))
        return r, q.call_args[0][1] if q.called else None

    def test_best_without_a_pick(self):
        self.assertEqual(self.route(None), ({"result": "queued", "sid": "a"}, "a"))

    def test_the_picked_one(self):
        self.assertEqual(self.route("b"), ({"result": "queued", "sid": "b"}, "b"))

    def test_new_is_left_to_the_caller(self):
        self.assertEqual(self.route("new"), (None, None))

    def test_unknown_session(self):
        with mock.patch.object(asks.fit, "known", return_value=([], {})):
            with self.assertRaises(asks.i18n.UserError):
                self.route("zzz")


    def test_a_live_codex_session_is_live_everywhere(self):
        """AG-1, ARCH-22 (#810): the reviewer's case: a Codex session works on ABC-1 in a terminal. Lists see it live,
        and a task handed through them goes to its queue: never a resume that starts it a second time."""
        from mycenter import agents
        from mycenter.board import views, base
        from mycenter.sessions import core
        e = core.Entry(id="s", path="/s.jsonl")
        e.cwd, e.agent, e.n_prompts, e.title = os.getcwd(), "codex", 1, "ABC-1"
        cx = {"agent": "codex", "entry": {"id": "s", "cwd": os.getcwd()}, "host": "term", "status": "busy", "tty": "/dev/ttys9"}
        with mock.patch.dict(base.INDEX.entries, {"s": e}, clear=True), \
                mock.patch.object(agents.claude, "live_sessions", return_value=[]), \
                mock.patch.object(agents.codex, "live_sessions", return_value=[cx]), \
                mock.patch.object(agents.codex, "launch") as launch, mock.patch.object(agents.codex, "send") as send, \
                mock.patch.object(agents.codex, "in_app", return_value=False), mock.patch.object(asks.actions, "update_state"):
            opts = views.lists_view({"items": [{"key": "ABC-1", "urgent": True}]})["items"][0]["sessions"]
            self.assertTrue(opts and opts[0]["live"])
            # a row made before the session came back says closed: asked now, it is live
            r = asks.ask_route([{**opts[0], "live": False}], "review", "s")
            self.assertEqual((r["result"], launch.call_count, send.call_count), ("queued", 0, 1))

    def test_no_view_reads_one_agents_sessions_alone(self):
        """AG-1 (#810): the sessions every view looks at come with every agent's live ones: fit.known takes them, and
        only board.base.known gives them."""
        import inspect
        self.assertIn("live_sessions", inspect.signature(fit.known).parameters)
        for _, name in code_files():
            with open(name, encoding="utf-8") as f:
                src = f.read()
            if not name.replace(os.sep, "/").endswith("mycenter/board/base.py"):
                self.assertNotRegex(src, r"fit\.known\(", name)
            if not name.replace(os.sep, "/").endswith(("mycenter/agents/claude.py", "mycenter/sessions/core.py")):
                self.assertNotRegex(src, r"core\.live_sessions\(", name)



class TheTask(unittest.TestCase):
    """W-3: the task follows the role and what changed: my PR is fixed; one I review is reviewed, or reviewed again when
    it waits for me again (the Radar's word, or the author pushed after my review), checked against my earlier remarks."""
    PR = {"url": "https://x/pr/9", "repo": "r", "id": 9, "title": "T", "branch": "b", "author": "ann"}

    def test_kind(self):
        rev = {**self.PR, "role": "reviewer", "reasons": [{"code": "not_looked"}]}
        self.assertEqual(asks.pr_kind({**self.PR, "role": "author"}, {"again": True}), "fix")
        self.assertEqual(asks.pr_kind(rev, {}), "review")
        self.assertEqual(asks.pr_kind(rev, {"again": True}), "review_again")
        self.assertEqual(asks.pr_kind({**rev, "reasons": [{"code": "you_changes_pushed"}]}, {}), "review_again")

    def test_texts(self):
        again = asks.i18n.pr_ask("en", self.PR, "Not looked", "review_again")
        self.assertIn("my earlier remarks", again)
        self.assertNotIn("\n", again)  # typed into a live session: one line
        self.assertIn("Review PR https://x/pr/9", asks.i18n.pr_ask("en", self.PR, "", "review"))
        self.assertNotIn("reviewers' comments", asks.i18n.pr_ask("en", self.PR, "", "review"))  # a review is not a fix
        self.assertIn("reviewers' comments", asks.i18n.pr_ask("en", self.PR, ""))
        self.assertIn("Снова ревью", asks.i18n.pr_prompt("review_again", "ru", self.PR, "x"))

    def test_verdict(self):
        """W-3: every review task asks, besides the remarks, for a recommended verdict; a fix task does not."""
        for kind in ("review", "review_again"):
            for lang in ("ru", "en", "id", "el"):
                text = asks.i18n.pr_prompt(kind, lang, self.PR, "x")
                self.assertTrue(any(w in text for w in ("вердикт", "verdict", "ετυμηγορία")), (kind, lang))
            self.assertIn("recommended verdict", asks.i18n.pr_ask("en", self.PR, "", kind))
        self.assertNotIn("verdict", asks.i18n.pr_ask("en", self.PR, ""))


if __name__ == "__main__":
    unittest.main()
