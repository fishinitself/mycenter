"""AG-7 (#332): every feature for every agent. The rows come from the code (the server's routes, the agents'
capabilities, the stages of a session's life), the columns from the agents' registry; each cell is a test, an
exception AG-0 names, or a gap of the spec's Gaps. A route, a capability, a stage or an agent with no cell fails."""
import ast, importlib, inspect, os, re, unittest
import unittest.mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter import agents
from mycenter.agents import base

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Routes that do not act on a session (the board's settings, its sources, its own state).
NOT_SESSION = {
    "/api/version", "/api/usage", "/api/tasks", "/api/mail", "/api/calendar", "/api/prs", "/api/settings", "/api/ops",
    "/api/config", "/api/feed/*", "/api/places", "/api/projects", "/api/jira", "/api/cc/*", "/api/lists/write",
    "/api/lists/choices", "/api/lists/write/status", "/api/lists/placement", "/api/lists/seen", "/api/tasks/preview",
    "/api/tasks/boards", "/api/tasks/teams", "/api/tasks/projects", "/api/tasks/views", "/api/update/get",
    "/api/update/check", "/api/update/restart", "/api/prs/seen", "/api/refresh", "/api/model/retry", "/api/radar/consent",
    "/api/builds/approve", "/api/fix/candidates", "/api/fix/apply", "/api/settings/preview", "/api/teams/signin", "/api/teams/send", "/api/teams/people", "/api/teams/write", "/api/agent",
    "/api/teams/status", "/api/teams/signout", "/api/settings/test", "/api/text_to", "/api/sessions/prompt",
    "/api/places/add_repo", "/api/places/remove", "/api/workspace/forget", "/api/suggest", "/api/suggest/apply",
    "/api/suggest/quiet", "/api/power_on_seen",
}

# Routes on a session that keep to the board's own state (a note, a snooze, a link): their handler never reaches an
# agent, which the test reads in its code.
BOARD = {"/api/human", "/api/note", "/api/snooze", "/api/link", "/api/later", "/api/hide_ref", "/api/dismiss", "/api/pending/clear"}

# Routes on a session that are one of the rows below: its cells check them.
VIA = {
    "/api/focus": "cap:focus", "/api/front": "cap:focus", "/api/close": "cap:close", "/api/resume": "cap:resume",
    "/api/new": "cap:new", "/api/from_jira": "cap:new", "/api/tasks/start": "cap:new", "/api/prs/session": "cap:new",
    "/api/reply": "cap:send", "/api/stranded": "cap:send", "/api/feed/ask": "cap:send", "/api/mail/ask": "cap:send",
    "/api/prs/ask": "cap:send", "/api/props": "cap:rename", "/api/hook/stop": "cap:send_later",
    "/api/reports": "reports", "/api/timeline": "timeline", "/api/state": "stage:live", "/api/archive": "stage:archive", "/api/history": "stage:search",
    "/api/handoff": "handoff", "/api/handoff/status": "handoff", "/api/close_note": "helper",
    "/api/power_off": "power", "/api/power_on": "power", "/api/power_forget": "power", "/api/mcp/*": "tools",
}

# A cell: "test:<module>.<Class>.<method>" or "test:<file>.mjs:<words of its check>"; "except:<AG-0 tag>": the agent
# cannot do it; "gap:G<n>#<issue>": the board does not do it yet; "same:<row>": another row's cell covers it.
MATRIX = {
    "reports": {"claude": "test:test_reports.Reports.test_request", "codex": "test:test_reports.Reports.test_request"},
    "timeline": {"claude": "test:test_timeline.Timeline.test_day", "codex": "test:test_timeline.Timeline.test_day"},
    "cap:focus": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later",
                  "codex": "test:test_codex.Where.test_terminals_and_the_app"},
    "cap:new": {"claude": "test:test_agents.Layer.test_claude_does_what_it_did", "codex": "test:test_codex.Launch.test_in_a_tab"},
    "cap:resume": {"claude": "test:test_launch.PermissionMode.test_resumed_session_keeps_its_own",
                   "codex": "test:test_codex.Where.test_cd_and_resume"},
    "cap:fork": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later",
                 "codex": "test:test_codex.Launch.test_in_a_tab"},
    "cap:send": {"claude": "test:test_agents.Layer.test_claude_does_what_it_did",
                 "codex": "test:test_codex.ReadOnly.test_the_board_keeps_to_it"},
    "cap:send_later": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later",
                       "codex": "same:cap:send"},  # CX-8: Codex's own queue runs a text when the thread is free
    "cap:close": {"claude": "test:test_recaps.CloseWithoutWaiting.test_closed_before_the_note",
                  "codex": "test:test_codex.LeftAlone.test_close_and_properties"},
    "cap:leave": {"claude": "test:test_agents.Layer.test_claude_does_what_it_did",
                  "codex": "test:test_codex.LeftAlone.test_close_and_properties"},
    "cap:rename": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later",
                   "codex": "test:test_codex.LeftAlone.test_close_and_properties"},
    "cap:color": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later",
                  "codex": "test:test_codex.Colors.test_chosen_on_the_board_and_painted"},  # #438: the board keeps it
    "cap:compact": {"claude": "test:test_agents.Layer.test_claude_does_what_it_did", "codex": "except:settings"},
    "cap:model": {"claude": "test:test_agents.ClaudeActions.test_color_model_fork_focus_send_later", "codex": "except:settings"},
    "stage:live": {"claude": "test:test_agents.Layer.test_every_session_says_its_agent",
                   "codex": "test:test_codex.History.test_what_the_card_shows"},
    "stage:earlier": {"claude": "test:browser_demo.mjs:earlier sessions fold",
                      "codex": "test:test_codex.ClosedThreads.test_in_the_archive_and_opened_again"},
    "stage:archive": {"claude": "test:test_board.ArchiveTree.test_a_closed_sessions_tree",
                      "codex": "test:test_codex.ClosedThreads.test_in_the_archive_and_opened_again"},
    "stage:off": {"claude": "test:test_agents.Off.test_claude_off", "codex": "test:test_agents.Off.test_codex_off"},  # #444
    "stage:search": {"claude": "test:test_history.History.test_roles_and_exclusions",
                     "codex": "test:test_history.History.test_roles_and_exclusions"},
    "handoff": {"claude": "test:test_modelgate.NoProjectSettings.test_the_handoff_fork_has_no_settings", "codex": "except:handoff"},
    "helper": {"claude": "test:test_recaps.CloseWithoutWaiting.test_closed_before_the_note", "codex": "except:helper"},
    "power": {"claude": "test:test_appstore.Store.test_close_all_and_switch_on", "codex": "test:test_codex.LeftAlone.test_close_all"},
    "tools": {"claude": "test:test_mcp.Answers.test_go_there", "codex": "test:test_codex.Tools.test_the_tool_server_passes_the_thread"},
}


def routes():
    """Every /api route the server answers, a prefix as "<prefix>*"."""
    with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
        src = f.read()
    out = set(re.findall(r'(?:p|u\.path) == "(/api/[^"]+)"', src))
    for group in re.findall(r"p in \(([^)]*)\)", src):
        out |= set(re.findall(r'"(/api/[^"]+)"', group))
    out |= {m + "*" for m in re.findall(r'(?:p|u\.path)\.startswith\("(/api/[^"]+/)"\)', src)}
    return out


def handler(route):
    """The module and function the server calls for a route, read in the route's own lines: ("sessionops", "snooze")."""
    with open(os.path.join(ROOT, "server.py"), encoding="utf-8") as f:
        src = f.read()
    m = re.search(r'p == "' + re.escape(route) + r'":(.*?)(?=\n\s+if p ==|\n\s+if p in |\Z)', src, re.S)
    call = m and re.search(r"\b(base|sessionops|asks|views|power|human)\.(\w+)\(", m.group(1))
    return (call.group(1), call.group(2)) if call else None


def ag0_tags():
    with open(os.path.join(ROOT, "docs", "rules.md"), encoding="utf-8") as f:
        m = re.search(r"\nAG-0\. (.*?)\nAG-1\.", f.read(), re.S)
    return set(re.findall(r"^\s+- `([a-z-]+)`:", m.group(1), re.M))


def gap_rows():
    with open(os.path.join(ROOT, "docs", "rules.md"), encoding="utf-8") as f:
        return {m.group(1): m.group(0) for m in re.finditer(r"^\| (G\d+) \|.*$", f.read(), re.M)}


def test_source(ref):
    """The code of a test a cell names, or None when it is gone."""
    if ".mjs:" in ref:
        name, words = ref.split(":", 1)
        path = os.path.join(ROOT, "tests", name)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return text if words in text else None
    mod, cls, meth = ref.split(".")
    path = os.path.join(ROOT, "tests", mod + ".py")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for node in ast.parse(text).body:
        if isinstance(node, ast.ClassDef) and node.name == cls:
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef) and fn.name == meth:
                    return ast.get_source_segment(text, node)
    return None


def problems(matrix=MATRIX, board=BOARD, via=VIA, not_session=NOT_SESSION, tags=None, gaps=None):
    """What the matrix leaves out or gets wrong; [] when every feature is checked for every agent."""
    tags, gaps = ag0_tags() if tags is None else tags, gap_rows() if gaps is None else gaps
    out = []
    every = routes()
    for r in sorted(every - board - set(via) - not_session):
        out.append(f"route {r}: say whether it acts on a session (VIA, BOARD) or not (NOT_SESSION)")
    for r in sorted((board | set(via) | not_session) - every):
        out.append(f"route {r}: the server has no such route")
    for r in sorted(board):
        h = handler(r)
        if not h:
            out.append(f"route {r}: its handler is not found")
            continue
        fn = getattr(importlib.import_module(f"mycenter.board.{h[0]}"), h[1])
        if re.search(r"\bagents?\b|agent_of|find_live|send_exit|launch", inspect.getsource(fn)):
            out.append(f"route {r}: {h[0]}.{h[1]} reaches an agent: give it a row of its own, not BOARD")
    rows = {f"cap:{c}" for c in base.CAPABILITIES} | {f"stage:{s}" for s in base.STAGES} | set(via.values())
    for row in sorted(rows - set(matrix)):
        out.append(f"{row}: no row")
    for row in sorted(set(matrix) - rows):
        out.append(f"{row}: nothing in the code has this row")
    used = set()
    for row, cells in sorted(matrix.items()):
        for a in sorted(agents.AGENTS):
            cell = cells.get(a) or ""
            kind, _, val = cell.partition(":")
            if kind == "test":
                src = test_source(val)
                if src is None:
                    out.append(f"{row} / {a}: {val} is gone")
                elif a != agents.default().name and ".mjs:" not in val and a not in src.lower():
                    out.append(f"{row} / {a}: {val} does not name {a}")
            elif kind == "except":
                used.add(val)
                if val not in tags:
                    out.append(f"{row} / {a}: except:{val} is not one of AG-0's exceptions")
            elif kind == "gap":
                g, _, issue = val.partition("#")
                if g not in gaps:
                    out.append(f"{row} / {a}: {g} is not in the spec's Gaps")
                elif not issue or f"#{issue}" not in gaps[g]:
                    out.append(f"{row} / {a}: {g} does not name the issue #{issue}")
            elif kind == "same":
                other = (matrix.get(val) or {}).get(a, "")
                if not other.startswith("test:"):
                    out.append(f"{row} / {a}: same:{val} is not a tested cell")
            else:
                out.append(f"{row} / {a}: empty")
    for t in sorted(tags - used):
        out.append(f"AG-0's exception `{t}` is in no cell")
    return out


class Matrix(unittest.TestCase):
    def test_every_feature_for_every_agent(self):  # AG-7
        self.assertEqual(problems(), [])

    def test_it_catches_what_it_is_for(self):  # AG-7: the misses it must not let through
        self.assertTrue(any("/api/x" in p for p in problems(via={**VIA, "/api/x": "cap:send"})), "a route the server has not")
        cut = {k: dict(v) for k, v in MATRIX.items()}
        cut["stage:archive"].pop("codex")
        gaps = {"G99": "| G99 | X | a gap for the test: #1 |"}
        gapped = {**MATRIX, "power": {**MATRIX["power"], "codex": "gap:G99#2"}}
        self.assertIn("power / codex: G99 does not name the issue #2", problems(matrix=gapped, gaps=gaps))
        self.assertIn("stage:archive / codex: empty", problems(matrix=cut))
        moved = {**MATRIX, "power": {**MATRIX["power"], "codex": "except:power"}}
        self.assertIn("power / codex: except:power is not one of AG-0's exceptions", problems(matrix=moved))
        less = set(NOT_SESSION) - {"/api/usage"}
        self.assertIn("route /api/usage: say whether it acts on a session (VIA, BOARD) or not (NOT_SESSION)", problems(not_session=less))
        with unittest.mock.patch.dict(agents.AGENTS, {"third": agents.codex}):
            self.assertIn("cap:send / third: empty", problems())
        self.assertTrue(any("reaches an agent" in p for p in problems(board=BOARD | {"/api/props"}, via={k: v for k, v in VIA.items() if k != "/api/props"})))


if __name__ == "__main__":
    unittest.main()
