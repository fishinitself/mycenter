#!/usr/bin/env python3
"""The plugin's Stop hook, for Claude Code and Codex: as a turn ends, first the text the board queued for an app
session, then the turn's mark (TURN-15, #407).

1. The queue: nothing can be typed into a Claude app session from outside, so the board queues the text (a question
   about a PR, a mail, a Jira question) while the session is busy; here the board hands it over and drops it from its
   queue, and the hook blocks the stop with the text as the reason, so Claude goes on with it. Only in Claude app
   sessions (a terminal session's queue is typed into its tab).
2. The mark: when the turn's final answer has no mark (TURN-11) and is not exact output (TURN-16), the hook blocks the
   stop once with marks.REPAIR, and the next answer is the repair. Never in headless runs (TURN-16), never twice in a
   turn (stop_hook_active), and never ahead of a queued message.

Each stop is counted once in marks-stats.json in the data directory (TURN-18): totals by agent and host, no text,
prompt, path or session id. Prints nothing when it lets the session stop; any failure lets it stop."""
import json, os, subprocess, sys, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DATA = os.environ.get("MYCENTER_HOME") or os.path.join(os.path.expanduser("~"), ".mycenter")
TAIL = 512 * 1024  # the transcript's end the hook reads: the turn's last answer is there


def agent():
    """claude or codex, and the host: Claude Code's entry point (cli, claude-desktop, sdk-…), Codex's own."""
    ep = os.environ.get("CLAUDE_CODE_ENTRYPOINT")
    return ("claude", ep or "cli") if ep is not None or os.environ.get("CLAUDECODE") else ("codex", "codex")


def headless(who, host):
    """TURN-16: a run with no user to read the mark: claude -p and the SDK, codex exec (the board's helpers load no
    plugin at all, SEC-16; these are other scripts' runs)."""
    if who == "claude":
        return host.startswith("sdk")
    if os.name == "nt":
        return False
    pid = os.getppid()
    for _ in range(4):  # the hook runs under a shell under codex
        try:
            out = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True, timeout=2).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return False
        if not out:
            return False
        ppid, _, cmd = out.partition(" ")
        if os.path.basename(cmd.split(" ")[0]) == "codex":
            return " exec" in cmd
        pid = int(ppid)
    return False


def board(path, body):
    """A call to the running board (POST with its token); raises when it does not answer."""
    with open(os.path.join(DATA, "token")) as f:
        token = f.read().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": token})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.load(r)


def queued(inp):
    """The board's queue for a Claude app session: its texts, handed over and dropped there."""
    return board("/api/hook/stop", {"sid": inp["session_id"]}).get("texts") or []


def words():
    """TURN-12b (#665): the marks instruction's words and version from the running board, the newest code there is
    (this process keeps the hooks of the plugin it started with); this copy's own when the board does not answer."""
    try:
        w = board("/api/hook/marks", {})
        if all(isinstance(w.get(k), str) and w[k] for k in ("token", "instruction", "refresh", "repair")):
            return w
    except Exception:
        pass
    sys.path.insert(0, ROOT)
    from mycenter.sessions import marks
    return marks.words()


def count(who, host, what):
    """TURN-18: one stop counted once, totals only."""
    path = os.path.join(DATA, "marks-stats.json")
    try:
        with open(path) as f:
            stats = json.load(f)
    except (OSError, ValueError):
        stats = {}
    c = stats.setdefault(who, {}).setdefault(host, {})
    c[what] = c.get(what, 0) + 1
    os.makedirs(DATA, exist_ok=True)
    tmp = path + ".%d.tmp" % os.getpid()
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(stats, f)
    os.replace(tmp, path)


def instructed(sid):
    """TURN-12: the SessionStart hook gave this session the instruction (hooks/marks.py notes it)."""
    try:
        with open(os.path.join(DATA, "marks-sessions.json")) as f:
            return sid in json.load(f)
    except (OSError, ValueError):
        return False


def turn_mark(who, inp):
    """The turn's answer and its mark. Claude: the transcript's end, read as the board reads it; Codex: the answer the
    hook is given. TURN-12b (#665): the running board reads it, with the instruction it gave; this copy when it does not
    answer."""
    recs = tail(inp["transcript_path"]) if who == "claude" and inp.get("transcript_path") else None
    try:
        return board("/api/hook/mark", {"agent": who, "records": recs, "message": inp.get("last_assistant_message")}).get("result")
    except Exception:
        pass
    sys.path.insert(0, ROOT)
    from mycenter.sessions import marks
    return marks.read(who if recs is not None else "codex", recs, inp.get("last_assistant_message"))


def tail(path):
    """A Claude transcript's end as records (a cut first line is no record)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(max(0, size - TAIL))
        data = f.read()
    recs = []
    for line in data.splitlines()[1 if size > TAIL else 0:]:
        try:
            recs.append(json.loads(line))
        except ValueError:
            pass
    return recs


def main():
    inp = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    who, host = agent()
    if not inp.get("session_id") or headless(who, host):
        return
    if host == "claude-desktop" and not inp.get("stop_hook_active"):
        try:
            texts = queued(inp)
        except Exception:
            texts = []
        if texts:
            count(who, host, "queued")
            print(json.dumps({"decision": "block", "reason": "The user sent this from MY CENTER while you were working; "
                              "treat it as their next message:\n\n" + "\n\n".join(texts)}))  # ASCII: a Windows pipe may not take UTF-8
            return
    if not instructed(inp["session_id"]):  # never asked for a mark it was not told about
        count(who, host, "uninstructed")
        return
    r = turn_mark(who, inp)
    if inp.get("stop_hook_active"):  # the answer to a block: a repair, or the queued message's turn
        if who == "codex" or (r and r["repaired"]):
            count(who, host, "repaired" if r and r["mark"] else "repair_failed")
        return
    if r is None:
        count(who, host, "no_answer")
    elif r["exact"]:
        count(who, host, "exact")
    elif r["mark"]:
        count(who, host, "marked")
    else:
        count(who, host, "asked")
        print(json.dumps({"decision": "block", "reason": words()["repair"]}))  # ASCII: a Windows pipe may not take UTF-8


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
