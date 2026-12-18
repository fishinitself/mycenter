#!/usr/bin/env python3
"""The MY CENTER demo (docs/rules.md DEMO-1..DEMO-5): the board on a made-up world, beside yours and apart from it.

    python3 bin/demo.py [--port 7790] [--dir DIR]

It builds the world of demo/scenario.json in DIR (by default ~/.mycenter-demo, made anew each run), starts a
stand-in process for each live session and the board on them, prints the page's address, and stops it all on Ctrl+C.
Your board, its data, your sessions and your sources are not touched."""
import argparse, json, os, shutil, signal, socket, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from mycenter.board import demo, demo_mock  # noqa: E402


def free(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=7790)
    ap.add_argument("--dir", default=os.path.join(os.path.expanduser("~"), ".mycenter-demo"))
    ap.add_argument("--live", type=int, help="keep only the first N live sessions open, the rest in the archive: the board with few sessions")
    a = ap.parse_args()
    if not free(a.port):
        sys.exit(f"port {a.port} is taken: --port another")
    if os.path.exists(a.dir):
        if not os.path.exists(os.path.join(a.dir, ".mycenter-demo")):
            sys.exit(f"{a.dir} exists and is not a demo's world: --dir another")
        shutil.rmtree(a.dir)
    procs = []

    def stop(*_):
        for p in procs:
            p.terminate()
        sys.exit(0)
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    with open(demo.SCENARIO, encoding="utf-8") as f:
        sc = json.load(f)
    if a.live is not None:  # DEMO-2: the same world, fewer of its sessions open
        for s in [s for s in sc["sessions"] if s.get("live")][a.live:]:
            s["live"] = False
    scenario = os.path.join(tempfile.mkdtemp(prefix="mycenter-demo-"), "scenario.json")
    with open(scenario, "w", encoding="utf-8") as f:
        json.dump(sc, f)
    live = [s["id"] for s in sc["sessions"] if s.get("live")]
    pids, ttys = {}, {}
    for sid in live:
        p = demo.stand_in(pty=True)  # DEMO-3: a terminal of the demo's own, typed into by its driver (terminals.Demo)
        procs.append(p)
        pids[sid] = p.pid
        if getattr(p, "tty", None):
            ttys[p.tty] = sid
    now = time.time()
    if not free(a.port + 1):
        sys.exit(f"port {a.port + 1} (the demo's sources) is taken: --port another")
    _, mock = demo_mock.serve(sc, now, a.port + 1)  # DEMO-6: Jira, Bitbucket and the calendar of the world
    w = demo.build(a.dir, pids, scenario=scenario, now=now, mock=mock)
    env = {**os.environ, "MYCENTER_HOME": w["data"], "MYCENTER_CLAUDE_HOME": w["claude"], "MYCENTER_PORT": str(a.port),
           "MYCENTER_SLACK_API": mock + "/slack/api/", "MYCENTER_LINEAR_API": mock + "/linear/graphql",  # DEMO-10
           "MYCENTER_CLAUDE_CLI": os.path.join(a.dir, "bin", "claude"),  # DEMO-4: no model is asked
           "CODEX_HOME": os.path.join(a.dir, "codex"), "MYCENTER_CODEX_CLI": os.path.join(a.dir, "bin", "codex"),  # DEMO-13
           "MYCENTER_DEMO_TTYS": os.path.join(a.dir, "ttys.json")}  # DEMO-3: the stand-ins' terminals, the demo's driver's
    with open(env["MYCENTER_DEMO_TTYS"], "w", encoding="utf-8") as f:
        json.dump(ttys, f)
    procs.append(subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], env=env, start_new_session=True))
    for _ in range(120):
        if not free(a.port):
            break
        time.sleep(0.5)
    print(f"MY CENTER demo: http://127.0.0.1:{a.port}  ({len(live)} live sessions; its Jira, Bitbucket and calendar at {mock};"
          f" the world is in {a.dir}; Ctrl+C stops it)", flush=True)
    while all(p.poll() is None for p in procs):
        time.sleep(1)
    stop()


if __name__ == "__main__":
    main()
