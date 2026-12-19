"""CARD-37: a short goal for the current request and a coarse tool activity."""
import json
import re
import threading

_lock = threading.Lock()
_goals: dict = {}
# Match only a whole, object-free instruction. "Run the release build" is a new subject.
_FOLLOW = re.compile(
    r"(?:(?:давай|да,?) )?(?:да|давай|ок|дальше|продолжай|сделай|делай|запусти|интегрируй|обнови|мерж|мержи|вливай|"
    r"yes|ok(?:ay)?|continue|go on|keep going|go ahead|do it|run it|integrate it|merge(?: it)?|"
    r"ya|lanjut|jalankan|gabungkan|ναι|συνέχισε|τρέξε το)[.! ]*", re.I)


def follows(text):
    return bool(_FOLLOW.fullmatch(" ".join((text or "").split())))


def plain(text, limit=100):
    text = re.sub(r"\[([^\]\n]+)\]\(https?://[^)\n]+\)", r"\1", text[:2000])
    text = re.sub(r"^\s*(?:#{1,6}|[-*])\s+", "", text)
    text = " ".join(text.replace("**", "").replace("`", "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def subject(entry):
    prompt = entry.get("last_prompt") or ""
    if prompt and not follows(prompt):
        return plain(prompt)
    if entry.get("subject"):
        return entry["subject"]
    # Older cached entries have only the short dialogue tail.
    return next((plain(t["text"]) for t in reversed(entry.get("turns") or [])
                 if t.get("who") == "you" and t.get("text") and not follows(t["text"])), "")


def detail(row, goal, recap):
    label, e = row.get("label") or {}, row["entry"]
    if label.get("snoozed") or not e.get("visible_reply"):
        return ""
    text = (e.get("last_text") or "").strip()
    if row.get("lane") == "me" and label.get("code") == "question":
        # Put the question first when a long explanation precedes it on the same line.
        line = text.splitlines()[-1] if text.endswith(("?", "？")) else ""
        if len(line) > 100:
            line = re.split(r"(?<=[.!?])\s+", line)[-1]
    elif row.get("lane") == "done" and label.get("code") == "ready":
        line = recap.get("done") or (text.splitlines()[0] if text else "")
    else:
        return ""
    if line.lstrip().startswith(("```", "|", "<")):
        return ""
    value = plain(line, 140)
    return "" if value.casefold() == goal.casefold() else value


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


def headlines(live, recaps):
    """Keep only live goals in memory. An explicit short acknowledgement continues the previous goal."""
    with _lock:
        ids = {s["entry"]["id"] for s in live}
        for sid in _goals.keys() - ids:
            del _goals[sid]
        for s in live:
            e = s["entry"]
            sid, request = e["id"], _request(e)
            old, goal = _goals.get(sid, (None, ""))
            if old and old != request:
                previous, now = old[2] or 0, request[2] or 0
                # A skipped refresh can span several follow-ups or a whole change of subject.
                anchor = e.get("subject_at")
                if follows(e.get("last_prompt")) and now > previous and (
                        now == previous + 1 or (anchor is not None and anchor <= previous)):
                    _goals[sid] = (request, goal)
                else:
                    del _goals[sid]
                    goal = ""
            recap = recaps.get(sid) or {}
            s["focus"] = plain(goal or recap.get("task") or subject(e))
            s["focus_detail"] = detail(s, s["focus"], recap)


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
