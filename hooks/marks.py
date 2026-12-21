#!/usr/bin/env python3
"""The plugin's SessionStart hook for the turn's mark (TURN-12, #407): gives the session the instruction, with the
protocol's token, as its context. Claude Code and Codex both take a SessionStart hook's additionalContext. Nothing in
headless runs (claude -p, the SDK, codex exec: TURN-16); any failure gives nothing."""
import json, os, sys

HOOKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOOKS)
sys.path.insert(0, os.path.dirname(HOOKS))


def main():
    import stop  # the same agent and headless tests as the Stop hook
    from mycenter.sessions import marks
    who, host = stop.agent()
    if stop.headless(who, host):
        return
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": marks.INSTRUCTION}}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
