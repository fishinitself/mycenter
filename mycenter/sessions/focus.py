"""CARD-37: a short goal for the current request and a coarse tool activity."""
import json
import re
import threading

_lock = threading.Lock()
_goals: dict = {}
_ACK = re.compile(r"(?:yes|ok(?:ay)?|continue|да|ок|продолжай|ya|lanjut|ναι|συνέχισε)[.! ]*", re.I)


def _request(entry):
    return entry.get("last_prompt_ts"), hash(entry.get("last_prompt") or ""), entry.get("n_prompts")


def set_goal(entry, value):
    goal = " ".join(value.split()) if isinstance(value, str) else ""
    if not 1 <= len(goal) <= 60:
        return False
    with _lock:
        _goals[entry["id"]] = (_request(entry), goal)
    return True


def current_goal(entry):
    with _lock:
        request, goal = _goals.get(entry["id"], (None, ""))
        return goal if request == _request(entry) else ""


def headlines(live, tasks):
    """Keep only live goals in memory. An explicit short acknowledgement continues the previous goal."""
    with _lock:
        ids = {s["entry"]["id"] for s in live}
        for sid in _goals.keys() - ids:
            del _goals[sid]
        for s in live:
            e = s["entry"]
            sid, request = e["id"], _request(e)
            old, goal = _goals.get(sid, (None, ""))
            prompt = " ".join((e.get("last_prompt") or "").split())
            ack = _ACK.fullmatch(prompt)
            if old and old != request:
                if ack and (request[2] or 0) == (old[2] or 0) + 1:
                    _goals[sid] = (request, goal)
                else:
                    del _goals[sid]
                    goal = ""
            if ack and not goal:
                prompt = next((t["text"] for t in reversed(e.get("turns") or [])
                               if t.get("who") == "you" and t.get("text") and not _ACK.fullmatch(t["text"].strip())), "")
            s["focus"] = " ".join((goal or tasks.get(sid) or prompt).split())[:100]


def activity(tool, command=None):
    """Only recognize a command at its start. Never return the arguments."""
    if tool in ("Read", "Glob", "Grep"):
        return "read"
    if tool in ("Edit", "MultiEdit", "Write", "apply_patch"):
        return "edit"
    if tool in ("WebSearch", "WebFetch", "web_search"):
        return "web"
    if tool not in ("Bash", "exec_command", "shell_command") or not isinstance(command, str):
        return None
    cmd = command.strip()
    if re.match(r"(?:pytest|python[\d.]* -m (?:pytest|unittest)|(?:npm|cargo|mvn|(?:\./)?gradlew?) (?:run )?test)(?:\s|$)", cmd):
        return "test"
    if re.match(r"(?:npm run build|cargo build|mvn (?:package|compile)|(?:\./)?gradlew? (?:build|assemble))(?:\s|$)", cmd):
        return "build"
    if re.match(r"git push(?:\s|$)", cmd):
        return "push"
    if re.match(r"gh pr create(?:\s|$)", cmd):
        return "pr"
    return None


def codex_activity(call):
    args = call.get("arguments")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = None
    return activity(call.get("name"), args.get("cmd", args.get("command")) if isinstance(args, dict) else None)
