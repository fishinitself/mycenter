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
    from mycenter.sessions import marks
    who, host = stop.agent()
    if stop.headless(who, host):
        return
    sid = json.loads(sys.stdin.buffer.read().decode("utf-8")).get("session_id")
    if not sid or hook.told(sid) == marks.TOKEN:
        return
    hook.note(sid, marks.TOKEN)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": marks.REFRESH}}))  # ASCII


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
