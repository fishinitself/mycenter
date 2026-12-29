#!/usr/bin/env python3
"""The plugin's UserPromptSubmit hook (TURN-12a, #607): a session told an older version of the marks instruction gets
the current one once, with the user's next prompt, so a change reaches the open sessions without a restart. A session
told the current one, or a headless run, gets nothing; any failure gives nothing."""
import json, os, sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOOKS)
sys.path.insert(0, os.path.dirname(HOOKS))


def main():
    import stop, marks as hook
    who, host = stop.agent()
    if stop.headless(who, host):
        return
    sid = json.loads(sys.stdin.buffer.read().decode("utf-8")).get("session_id")
    w = stop.words()  # TURN-12b (#665): the running board's version, so an old process learns of a newer instruction
    if not sid or hook.told(sid) == w["token"]:
        return
    hook.note(sid, w["token"])
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": w["refresh"]}}))  # ASCII


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
