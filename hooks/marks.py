#!/usr/bin/env python3
"""The plugin's SessionStart hook for the turn's mark (TURN-12, #407): gives the session the instruction, with the
protocol's token, as its context. Claude Code and Codex both take a SessionStart hook's additionalContext. Notes the
session in marks-sessions.json in the data directory: the Stop hook asks for a mark only where the instruction went
(an open session the update found, or one whose agent has not trusted this hook, is never asked). Nothing in
headless runs (claude -p, the SDK, codex exec: TURN-16); any failure gives nothing."""
KEEP = 2000  # the sessions noted, the newest
import json, os, sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOOKS)
sys.path.insert(0, os.path.dirname(HOOKS))
import stop  # noqa: E402  the same agent and headless tests and data directory as the Stop hook


def _write(path, data):
    os.makedirs(stop.DATA, exist_ok=True)
    tmp = path + ".%d.tmp" % os.getpid()
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def told(sid):
    """The instruction's version this session was told (TURN-12a, #607): None when never, "" when before versions."""
    try:
        with open(os.path.join(stop.DATA, "marks-versions.json")) as f:
            v = json.load(f).get(sid)
    except (OSError, ValueError):
        v = None
    if v:
        return v
    try:
        with open(os.path.join(stop.DATA, "marks-sessions.json")) as f:
            return "" if sid in json.load(f) else None
    except (OSError, ValueError):
        return None


def note(sid, token):
    """Note the session as told (the Stop hook asks only those) and which version it was told."""
    path = os.path.join(stop.DATA, "marks-sessions.json")
    try:
        with open(path) as f:
            seen = [s for s in json.load(f) if s != sid]
    except (OSError, ValueError):
        seen = []
    _write(path, (seen + [sid])[-KEEP:])
    vpath = os.path.join(stop.DATA, "marks-versions.json")
    try:
        with open(vpath) as f:
            ver = {k: v for k, v in json.load(f).items() if k in seen}
    except (OSError, ValueError):
        ver = {}
    ver[sid] = token
    _write(vpath, ver)


def main():
    who, host = stop.agent()
    if stop.headless(who, host):
        return
    sid = json.loads(sys.stdin.buffer.read().decode("utf-8")).get("session_id")
    if not sid:
        return
    w = stop.words()  # TURN-12b (#665): the running board's, the newest; this copy's when it does not answer
    note(sid, w["token"])
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": w["instruction"]}}))  # ASCII: a Windows pipe may not take UTF-8


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
