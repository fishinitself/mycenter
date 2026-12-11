#!/usr/bin/env python3
"""Dialogue checks (#107): a real Claude sets up a test board, never the user's.

    python3 bin/dialogues.py [SCENARIO ...] [--runs N] [--model M] [--out DIR] [--port P]

Each scenario (tests/dialogues/*.json) starts from a board of a made-up world (the demo's: its gh and sources, none of
the user's) with the scenario's config, and runs `claude -p` with this repository's plugin, pointed at that board,
with no session written to disk, so nothing shows on the user's board. A scripted user says the scenario's first line
and answers each question from its table. Recorded per run: the questions asked, the tools called in order, whether a
read began after the last write (CFG-22), the config the board was left with, and what the board shows afterwards.

It asks a model and costs tokens: it is not part of the unit tests. Exit code 1 when a run missed its expectations."""
import argparse, collections, glob, json, os, re, shutil, socket, subprocess, sys, tempfile, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.board import demo, demo_mock  # noqa: E402

BOARD = "mcp__plugin_mycenter_board__"
PLUGIN = ROOT  # the plugin and board under test: --plugin, e.g. a worktree of an older commit to compare with
CLAUDE = shutil.which("claude") or "claude"  # the real one: the world's PATH puts the demo's stand-in first
WRITES = re.compile(r"_apply$|config_undo$|mcconfig\.py.* (patch|undo|apply)\b")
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
    return ",".join([BOARD + n for n in names] + ["Skill", "Bash(python3 *mcconfig.py*)", "Bash(gh auth status*)", "Read"])


def board(root, cfg, port):
    """A board of the demo's world with the scenario's config: -> (its processes, its env, the world)."""
    now = time.time()
    with open(demo.SCENARIO, encoding="utf-8") as f:
        sc = json.load(f)
    srv, mock = demo_mock.serve(sc, now, port + 1)
    w = demo.build(root, collections.defaultdict(lambda: 2 ** 22 + 7), now=now, mock=mock)  # its sessions are not live: no process
    gh = os.path.join(root, "bin", "gh")
    text = json.dumps(cfg).replace("{gh}", gh)
    with open(os.path.join(w["data"], "config.json"), "w", encoding="utf-8") as f:
        f.write(text)
    for x in ("prs.json", "lists.json", "calendar.json", "recaps.json", "index.json"):  # an empty board: nothing read yet
        try:
            os.remove(os.path.join(w["data"], x))
        except OSError:
            pass
    env = {**os.environ, "MYCENTER_HOME": w["data"], "MYCENTER_CLAUDE_HOME": w["claude"], "MYCENTER_PORT": str(port),
           "MYCENTER_SLACK_API": mock + "/slack/api/", "MYCENTER_LINEAR_API": mock + "/linear/graphql",
           "MYCENTER_CLAUDE_CLI": os.path.join(root, "bin", "claude"), "PATH": os.path.join(root, "bin") + os.pathsep + os.environ["PATH"]}
    p = subprocess.Popen([sys.executable, os.path.join(PLUGIN, "server.py")], env=env, start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        if not free(port):
            break
        time.sleep(0.5)
    return p, srv, env, w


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
           "--plugin-dir", PLUGIN, "--allowedTools", tools()] + (["--model", model] if model else [])
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1)

    def say(text):
        p.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}) + "\n")
        p.stdin.flush()
    out: dict = {"questions": [], "calls": [], "turns": 0, "cost": 0.0, "said": [sc["say"]], "texts": [], "init_tools": None}
    say(sc["say"])
    last = ""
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
                    shown = name.replace(BOARD, "board:") + (" " + inp.get("command", "")[:200] if name == "Bash" else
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
    p.stdin.close()
    try:
        p.wait(timeout=30)
    except subprocess.TimeoutExpired:
        p.kill()
    return out


def judge(sc, run, cfg, prs):
    """The scenario's expectations, and the read after the last write (CFG-22): -> [what missed]."""
    calls = [c["call"] for c in run["calls"]]
    writes = [i for i, c in enumerate(calls) if WRITES.search(c.split(" ", 1)[0]) or WRITES.search(c)]
    run["wrote"] = bool(writes)
    run["read_after_write"] = bool(writes) and ("--wait" in calls[writes[-1]] or any(READS.search(c.split(" ", 1)[0]) or READS.search(c) for c in calls[writes[-1] + 1:]))
    miss = []
    if writes and not run["read_after_write"]:
        miss.append("no read after the last write")
    e = sc.get("expect") or {}
    if "prs_mine_at_least" in e and len(prs.get("mine") or []) < e["prs_mine_at_least"]:
        miss.append(f"the board shows {len(prs.get('mine') or [])} of my PRs, expected {e['prs_mine_at_least']}+")
    for path, want in (e.get("config") or {}).items():
        v = cfg
        for k in path.split("."):
            v = v.get(k) if isinstance(v, dict) else None
        if v != want:
            miss.append(f"config {path} is {v!r}, expected {want!r}")
    if run["init_tools"] and run["init_tools"]["duplicates"]:
        miss.append("the board's tools were loaded twice")
    return miss


def run_one(path, model, port, out):
    with open(path, encoding="utf-8") as f:
        sc = json.load(f)
    name = os.path.splitext(os.path.basename(path))[0]
    root = tempfile.mkdtemp(prefix="mycenter-dialogue-")
    procs, srv, env, w = board(root, sc["config"], port)
    try:
        cwd = os.path.join(root, "work")
        os.makedirs(cwd, exist_ok=True)
        with open(os.path.join(out, f"{name}-{int(time.time())}.jsonl"), "w", encoding="utf-8") as log:
            run = converse(sc, env, cwd, model, log)
        with open(os.path.join(w["data"], "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        prs, end = {}, time.time() + 120  # what the board shows afterwards: its PRs once read
        while time.time() < end:
            prs = api(port, w["data"], "/api/prs")
            if prs.get("mine") or prs.get("errors"):
                break
            time.sleep(3)
        run.update({"scenario": name, "config": cfg, "prs": {k: [p.get("key") for p in prs.get(k) or []] for k in ("mine", "reviews")},
                    "prs_errors": prs.get("errors")})
        run["missed"] = judge(sc, run, cfg, prs)
        return run
    finally:
        procs.terminate()
        srv.shutdown()
        try:
            procs.wait(timeout=10)
        except subprocess.TimeoutExpired:
            procs.kill()
        shutil.rmtree(root, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--model", default="sonnet", help="the model of the test session (the configure skill's default: sonnet)")
    ap.add_argument("--port", type=int, default=7795)
    ap.add_argument("--plugin", default=ROOT, help="the plugin and board to test (default: this repository)")
    ap.add_argument("--out", default=os.path.join(tempfile.gettempdir(), "mycenter-dialogues"))
    a = ap.parse_args()
    global PLUGIN
    PLUGIN = os.path.abspath(a.plugin)
    paths = a.scenarios or sorted(glob.glob(os.path.join(ROOT, "tests", "dialogues", "*.json")))
    if not (free(a.port) and free(a.port + 1)):
        sys.exit(f"port {a.port} or {a.port + 1} is taken: --port another")
    os.makedirs(a.out, exist_ok=True)
    runs = [run_one(p, a.model, a.port, a.out) for p in paths for _ in range(a.runs)]
    for r in runs:
        print(json.dumps({k: r[k] for k in ("scenario", "turns", "questions", "said", "wrote", "read_after_write", "missed", "cost", "prs", "prs_errors")}
                         | {"config": r["config"], "calls": [c["call"] for c in r["calls"]], "last_words": (r["texts"] or [""])[-1][-600:]}, ensure_ascii=False, indent=1))
    with open(os.path.join(a.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(runs, f, ensure_ascii=False, indent=1)
    print("logs:", a.out)
    return 1 if any(r["missed"] for r in runs) else 0


if __name__ == "__main__":
    sys.exit(main())
