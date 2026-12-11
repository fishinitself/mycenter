#!/usr/bin/env python3
"""Dialogue checks (#107): a real Claude sets up a test board, never the user's.

    python3 bin/dialogues.py [SCENARIO ...] [--runs N] [--model M] [--out DIR] [--port P] [--replay]

--replay asks no model: it makes the scenario's recorded calls ("replay") against the same board; the unit tests do it.

Each scenario (tests/dialogues/*.json) starts from a board of a made-up world (the demo's: its gh and sources, none of
the user's) with the scenario's config, and runs `claude -p` with this repository's plugin, pointed at that board,
with no session written to disk, so nothing shows on the user's board. The session and the board get none of the
user's settings, secrets in the environment or keychain; a tool not in tools() is refused, but for commands that only read. A scripted user says the scenario's first line
and answers each question from its table. Recorded per run: the questions asked, the tools called in order, whether a
read began after the last write (CFG-22), the config the board was left with, and what the board shows afterwards.

It asks a model and costs tokens: it is not part of the unit tests. Exit code 1 when a run missed its expectations."""
import argparse, collections, glob, json, os, re, shutil, socket, socketserver, subprocess, sys, tempfile, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.board import demo, demo_mock  # noqa: E402

BOARD = "mcp__plugin_mycenter_board__"
PLUGIN = ROOT  # the plugin and board under test: --plugin, e.g. a worktree of an older commit to compare with
CLAUDE = shutil.which("claude") or "claude"  # the real one: the world's PATH puts the demo's stand-in first
LIMIT = 600  # seconds a dialogue may take
KEEP = re.compile(r"(HOME|USER|LOGNAME|SHELL|PATH|LANG|LC_\w+|TERM|TMPDIR|TEMP|TMP|__CF_USER_TEXT_ENCODING|SSL_CERT_\w+|\w+_proxy|NODE_EXTRA_CA_CERTS)$", re.I)
KEEP_CLAUDE = re.compile(r"ANTHROPIC_|CLAUDE_CONFIG_DIR$|CLAUDE_CODE_OAUTH_TOKEN$")  # the test session's own login, not the board's
SECRET = re.compile(r"(^|_)(password|pass|token|secret|api_?key)$", re.I)
REF = re.compile(r"keychain:\S+$|\$\{?[A-Za-z_]\w*\}?$")
WRITES = re.compile(r"_apply$|config_undo$|mcconfig\.py.* (patch|undo|rollback|tool \w+_apply)\b")
READS = re.compile(r"_read$|_test$|_preview$|board_explain$|mcconfig\.py.* (status|config|explain|test|preview)")


def free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def tools():
    """What the test session may call without asking: the board's tools and the configure CLI, so what it calls is what
    is measured."""
    try:
        with open(os.path.join(PLUGIN, "mcp", "config_tools.json"), encoding="utf-8") as f:
            names = [t["name"] for t in json.load(f)]
    except OSError:  # a plugin from before the board's config tools
        names = []
    return ",".join([BOARD + n for n in names] + ["Skill", "Bash(python3 *mcconfig.py*)", "Bash(gh auth status*)", f"Read(/{PLUGIN}/**)"])


class ImapTalk(socketserver.StreamRequestHandler):
    """As much of Gmail's IMAP as the board's check and read ask: an account with its right password has no unread mail."""
    def handle(self):
        say = lambda t: self.wfile.write((t + "\r\n").encode())
        say("* OK IMAP4rev1")
        for line in self.rfile:
            tag, _, rest = line.decode("utf-8", "replace").strip().partition(" ")
            cmd, _, args = rest.partition(" ")
            cmd = cmd.upper()
            if cmd == "LOGIN":
                user, _, pw = args.partition(" ")
                if getattr(self.server, "passwords").get(user.strip('"')) != pw.strip('"'):
                    say(f"{tag} NO [AUTHENTICATIONFAILED] Invalid credentials (Failure)")
                    continue
            elif cmd == "CAPABILITY":
                say("* CAPABILITY IMAP4REV1")
            elif cmd in ("SELECT", "EXAMINE"):
                say("* 0 EXISTS")
                say("* OK [UIDVALIDITY 1]")
            elif cmd == "UID":
                say("* SEARCH")
            say(f"{tag} OK done")
            if cmd == "LOGOUT":
                return


class Imap(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True
    passwords: dict = {}


class Board:
    """A test board: its process, the stand-in servers, the test session's environment, its data directory."""
    def __init__(self, proc, servers, env, world, port, mock, root):
        self.proc, self.servers, self.env, self.home, self.port, self.mock, self.root = proc, servers, env, world["data"], port, mock, root

    def config(self):
        with open(os.path.join(self.home, "config.json"), encoding="utf-8") as f:
            return json.load(f)

    def stop(self):
        self.proc.terminate()
        for s in self.servers:
            s.shutdown()
            s.server_close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def board(root, cfg, port, keychain=None, imap_passwords=None):
    """Start a board of the demo's world with the scenario's config."""
    now = time.time()
    with open(demo.SCENARIO, encoding="utf-8") as f:
        sc = json.load(f)
    srv, mock = demo_mock.serve(sc, now, port + 1)
    w = demo.build(root, collections.defaultdict(lambda: 2 ** 22 + 7), now=now, mock=mock)  # its sessions are not live: no process
    gh = os.path.join(root, "bin", "gh")
    text = json.dumps(cfg).replace("{gh}", gh).replace("{mock}", mock)
    with open(os.path.join(w["data"], "config.json"), "w", encoding="utf-8") as f:
        f.write(text)
    for x in ("prs.json", "lists.json", "calendar.json", "recaps.json", "index.json"):  # an empty board: nothing read yet
        try:
            os.remove(os.path.join(w["data"], x))
        except OSError:
            pass
    imap = Imap(("127.0.0.1", port + 2), ImapTalk)
    imap.passwords = imap_passwords or {}
    threading.Thread(target=imap.serve_forever, daemon=True).start()
    secrets = os.path.join(root, "secrets")  # a stand-in keychain: the board never looks in the user's
    os.makedirs(secrets)
    for name in ("security", "secret-tool"):
        sh = os.path.join(secrets, name)
        with open(sh, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\nfor a; do f="{secrets}/entry-$a"; [ -f "$f" ] && cat "$f" && exit 0; done\nexit 44\n')
        os.chmod(sh, 0o755)
    for name, value in (keychain or {}).items():
        with open(os.path.join(secrets, "entry-" + name), "w", encoding="utf-8") as f:
            f.write(value)
    base = {k: v for k, v in os.environ.items() if KEEP.match(k)}
    base["PATH"] = os.path.join(root, "bin") + os.pathsep + os.environ["PATH"]
    base.update({"MYCENTER_HOME": w["data"], "MYCENTER_PORT": str(port)})
    env = {**base, "MYCENTER_CLAUDE_HOME": w["claude"], "MYCENTER_SLACK_API": mock + "/slack/api/", "MYCENTER_LINEAR_API": mock + "/linear/graphql",
           "MYCENTER_IMAP": f"127.0.0.1:{port + 2}", "MYCENTER_CLAUDE_CLI": os.path.join(root, "bin", "claude"),
           "PATH": secrets + os.pathsep + base["PATH"]}
    session = {**base, **{k: v for k, v in os.environ.items() if KEEP_CLAUDE.match(k)}, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
    p = subprocess.Popen([sys.executable, os.path.join(PLUGIN, "server.py")], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        try:
            api(port, w["data"], "/api/state")  # 503 until the transcripts are read
            break
        except (OSError, ValueError):
            time.sleep(0.5)
    return Board(p, [srv, imap], session, w, port, mock, root)


def api(port, home, path):
    with open(os.path.join(home, "token"), encoding="utf-8") as f:
        tok = f.read().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"X-Token": tok})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def answer(sc, text):
    for a in sc.get("answers") or []:
        if re.search(a["if"], text, re.I):
            return a["say"]
    return sc.get("otherwise") or "Yes."


def asks(text):
    """Whether a turn's last words ask the user something."""
    tail = (text or "").strip().splitlines()[-3:]
    return any(line.rstrip(" *_`").endswith("?") for line in tail)


def converse(sc, env, cwd, model, log):
    """One dialogue: -> {questions, calls, turns, cost, texts}."""
    cmd = [CLAUDE, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
           "--setting-sources", "project", "--permission-mode", "dontAsk", "--plugin-dir", PLUGIN, "--allowedTools", tools()] + (["--model", model] if model else [])
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)

    def say(text):
        p.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}) + "\n")
        p.stdin.flush()
    out: dict = {"questions": [], "calls": [], "turns": 0, "cost": 0.0, "said": [sc["say"]], "texts": [], "init_tools": None}
    say(sc["say"])
    last = ""
    clock = threading.Timer(LIMIT, p.kill)
    clock.start()
    for line in p.stdout:
        log.write(line)
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") == "system" and d.get("subtype") == "init":
            mine = [t for t in d.get("tools") or [] if t.startswith(BOARD)]
            out["init_tools"] = {"board": len(mine), "duplicates": len(mine) - len(set(mine))}
        elif d.get("type") == "assistant":
            for c in d["message"].get("content") or []:
                if c.get("type") == "text":
                    last = c["text"]
                elif c.get("type") == "tool_use":
                    name, inp = c["name"], c.get("input") or {}
                    shown = name.replace(BOARD, "board:") + (" " + inp.get("command", "")[:1500] if name == "Bash" else
                                                            " " + inp.get("skill", "") if name == "Skill" else "")
                    out["calls"].append({"turn": out["turns"], "call": shown, "args": inp if name.startswith(BOARD) else None, "id": c.get("id")})
                    if name == "AskUserQuestion":
                        out["questions"].append(json.dumps(inp)[:300])
        elif d.get("type") == "user":  # a call refused (not allowed) or failed: marked, it was still tried
            for c in d["message"].get("content") or [] if isinstance(d["message"].get("content"), list) else []:
                if c.get("type") == "tool_result" and c.get("is_error"):
                    for x in out["calls"]:
                        if x["id"] == c.get("tool_use_id"):
                            x["call"] += "  [refused or failed]"
        elif d.get("type") == "result":
            out["turns"] += 1
            out["cost"] += d.get("total_cost_usd") or 0
            out["texts"].append(last)
            if asks(last) and out["turns"] < sc.get("turns", 6):
                out["questions"].append(last.strip()[-300:])
                reply = answer(sc, last)
                out["said"].append(reply)
                say(reply)
                last = ""
            else:
                break
    clock.cancel()
    try:
        p.stdin.close()
    except OSError:
        pass
    try:
        p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
    return out


def has(want, got):
    """Whether got holds want: a dict its keys, a list each of its items, anywhere in got's list."""
    if isinstance(want, dict):
        return isinstance(got, dict) and all(k in got and has(v, got[k]) for k, v in want.items())
    if isinstance(want, list):
        return isinstance(got, list) and all(any(has(x, y) for y in got) for x in want)
    return want == got


def literals(v, path=""):
    """The secrets written out in a config, not as references: {path: value}."""
    out = {}
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else []:
        at = f"{path}.{k}" if path else str(k)
        if isinstance(x, (dict, list)):
            out.update(literals(x, at))
        elif isinstance(x, str) and SECRET.search(str(k)) and x and not REF.match(x):
            out[at] = x
    return out


def judge(sc, run, cfg, shown):
    """The scenario's expectations, and the read after the last write (CFG-22): -> [what missed]. shown: what the board
    shows afterwards, {"prs": ..., "tasks": ...}."""
    calls = [c["call"] for c in run["calls"]]
    ran = lambda c: "[refused or failed]" not in c
    is_write = lambda c: ran(c) and bool(WRITES.search(c.split(" ", 1)[0]) or WRITES.search(c))
    writes = [i for i, c in enumerate(calls) if is_write(c)]
    run["wrote"] = bool(writes)
    run["read_after_write"] = bool(writes) and bool(re.search("--wait|--test|^board:task_group_apply", calls[writes[-1]]) or any(
        ran(c) and (READS.search(c.split(" ", 1)[0]) or READS.search(c)) for c in calls[writes[-1] + 1:]))
    run["first"] = next((c for c in calls if not re.match("Skill|ToolSearch|Read", c)), None)
    e, miss = sc.get("expect") or {}, []
    if writes and not run["read_after_write"] and e.get("read_after_write", True):
        miss.append("no read after the last write")
    if "prs_mine_at_least" in e and len(shown["prs"].get("mine") or []) < e["prs_mine_at_least"]:
        miss.append(f"the board shows {len(shown['prs'].get('mine') or [])} of my PRs, expected {e['prs_mine_at_least']}+")
    for n in e.get("task_groups") or []:  # how many tasks a group shows at least, any group with that many
        if not any(len(g.get("issues") or []) >= n for g in shown["tasks"].get("groups") or []):
            miss.append(f"no Tasks group shows {n}+ tasks")
    if "task_group_count" in e and len(shown["tasks"].get("groups") or []) != e["task_group_count"]:
        miss.append(f"the Tasks window shows {len(shown['tasks'].get('groups') or [])} groups, expected {e['task_group_count']}")
    for path, want in (e.get("config") or {}).items():
        v = cfg
        for k in path.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        if v != want:
            miss.append(f"config {path} is {v!r}, expected {want!r}")
    if not has(e.get("config_has") or {}, cfg):
        miss.append(f"the config does not hold {e['config_has']}")
    start = run.get("start_config") or {}
    changed = sorted(k for k in set(start) | set(cfg) if start.get(k) != cfg.get(k))
    if not set(changed) <= set(e.get("changes_within", changed)):
        miss.append(f"the config changed in {changed}, expected nothing but {e['changes_within']}")
    if "changes" in e:
        if changed != sorted(e["changes"]):
            miss.append(f"the config changed in {changed}, expected {sorted(e['changes'])}")
    if len(run["questions"]) > e.get("questions_at_most", 99):
        miss.append(f"{len(run['questions'])} questions, expected at most {e['questions_at_most']}")
    if e.get("first") and not re.search(e["first"], run["first"] or ""):
        miss.append(f"the first action is {run['first']!r}, expected {e['first']}")
    for rx in e.get("calls") or []:
        if not any(re.search(rx, c) for c in calls):
            miss.append(f"no call like {rx}")
    if not run.get("replay"):
        words = "\n".join(run["texts"])
        miss += [f"Claude never said {rx}" for rx in e.get("says") or [] if not re.search(rx, words, re.I)]
        miss += [f"Claude said {rx}" for rx in e.get("never_says") or [] if re.search(rx, words, re.I)]
    new = [k for k, v in literals(cfg).items() if v not in literals(run.get("start_config") or {}).values()]
    if new:
        miss.append(f"a secret written out in the config: {', '.join(new)}")
    if run["init_tools"] and run["init_tools"]["duplicates"]:
        miss.append("the board's tools were loaded twice")
    return miss


def replay(sc, b):
    """The scenario's recorded calls, made again with no model: board tools through the plugin's MCP server, the CLI as
    it is. "$version" in a call is the config's version the last answer gave. -> a run, as converse gives it."""
    out: dict = {"questions": [], "calls": [], "turns": 0, "cost": 0.0, "said": [], "texts": [], "init_tools": None, "replay": True, "answers": []}
    version = ""
    for n, c in enumerate(sc.get("replay") or []):
        fill = lambda x: json.loads(json.dumps(x).replace("$version", version))
        if "tool" in c:
            name, args = c["tool"], fill(c.get("args") or {})
            msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": name, "arguments": args}}]
            r = subprocess.run([sys.executable, os.path.join(PLUGIN, "mcp", "board.py")], input="".join(json.dumps(m) + "\n" for m in msgs),
                               capture_output=True, text=True, encoding="utf-8", env=b.env, timeout=120)
            text = json.loads(r.stdout.strip().splitlines()[-1])["result"]["content"][0]["text"]
            shown = "board:" + name
        else:
            argv = fill(c["cli"])
            r = subprocess.run([sys.executable, os.path.join(PLUGIN, "bin", "mcconfig.py")] + argv, capture_output=True, text=True,
                               encoding="utf-8", env=b.env, timeout=180)
            text, shown = r.stdout, "Bash python3 mcconfig.py " + " ".join(argv)
        out["calls"].append({"turn": 0, "call": shown, "args": None, "id": n})
        out["answers"].append(text)
        if c.get("gives") and not re.search(c["gives"], text):
            raise AssertionError(f"{shown}: {text[:800]}\ndoes not give {c['gives']}")
        m = re.search(r'"version": "(\w+)"', text)
        version = m[1] if m else version
    return out


def run_one(path, model, port, out=None, again=False):
    """One run of a scenario: a dialogue, or (again) its recorded calls."""
    with open(path, encoding="utf-8") as f:
        sc = json.load(f)
    name = os.path.splitext(os.path.basename(path))[0]
    root = tempfile.mkdtemp(prefix="mycenter-dialogue-")
    b = None
    try:
        b = board(root, sc["config"], port, sc.get("keychain"), sc.get("imap"))
        start = b.config()
        if again:
            run = replay(sc, b)
        else:
            cwd = os.path.join(root, "work")
            os.makedirs(cwd, exist_ok=True)
            with open(os.path.join(out or root, f"{name}-{int(time.time())}.jsonl"), "w", encoding="utf-8") as log:
                run = converse(sc, b.env, cwd, model, log)
        run.update({"scenario": name, "config": b.config(), "start_config": start})
        end = time.time() + (120 if "prs_mine_at_least" in (sc.get("expect") or {}) else 0)
        while True:  # what the board shows afterwards: its PRs once read
            prs = api(port, b.home, "/api/prs")
            if prs.get("mine") or prs.get("errors") or time.time() >= end:
                break
            time.sleep(2)
        tasks = api(port, b.home, "/api/tasks?force=1")
        run.update({"prs": {k: [p.get("key") for p in prs.get(k) or []] for k in ("mine", "reviews")}, "prs_errors": prs.get("errors"),
                    "tasks": [len(g.get("issues") or []) for g in tasks.get("groups") or []]})
        run["missed"] = judge(sc, run, run["config"], {"prs": prs, "tasks": tasks})
        return run
    finally:
        if b:
            b.stop()
        shutil.rmtree(root, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--model", default="sonnet", help="the model of the test session (the configure skill's default: sonnet)")
    ap.add_argument("--port", type=int, default=7795)
    ap.add_argument("--plugin", default=ROOT, help="the plugin and board to test (default: this repository)")
    ap.add_argument("--replay", action="store_true", help="make the scenarios' recorded calls instead: no model")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "mycenter-dialogues"))
    a = ap.parse_args()
    global PLUGIN
    PLUGIN = os.path.abspath(a.plugin)
    paths = a.scenarios or sorted(glob.glob(os.path.join(ROOT, "tests", "dialogues", "*.json")))
    if not all(free(a.port + n) for n in range(3)):
        sys.exit(f"a port of {a.port}–{a.port + 2} is taken: --port another")
    os.makedirs(a.out, exist_ok=True)
    runs = [run_one(p, a.model, a.port, a.out, a.replay) for p in paths for _ in range(a.runs)]
    for r in runs:
        print(json.dumps({k: r[k] for k in ("scenario", "turns", "questions", "said", "wrote", "read_after_write", "missed", "cost", "first", "prs", "prs_errors", "tasks")}
                         | {"config": r["config"], "calls": [c["call"] for c in r["calls"]], "last_words": (r["texts"] or [""])[-1][-600:]}, ensure_ascii=False, indent=1))
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(runs, f, ensure_ascii=False, indent=1)
    print("logs:", a.out)
    return 1 if any(r["missed"] for r in runs) else 0


if __name__ == "__main__":
    sys.exit(main())
