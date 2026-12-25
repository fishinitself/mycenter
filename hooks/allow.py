#!/usr/bin/env python3
"""PreToolUse hook for the plugin's own board tools (MCP-1): they ask the user no permission. They read the board, bring
a tab forward, or link a key to the session, which the user undoes on the board. A config tool that writes (MCP-8:
github_prs_apply, bitbucket_prs_apply, list_apply, task_group_apply, mail_apply, calendar_apply, radar_apply, sessions_apply, workspace_apply, config_undo) is not allowed here: the configure and onboard skills allow it, elsewhere the user is
asked, as for mcconfig.py."""
import json, sys

SENDS = ("teams_reply", "teams_message")  # TEAMS-12: sends as the user; Claude Code asks too, beside the system's dialog
WRITES = ("github_prs_apply", "bitbucket_prs_apply", "list_apply", "task_group_apply", "mail_apply", "calendar_apply", "radar_apply", "sessions_apply", "workspace_apply", "config_undo")  # mycenter/board/cfgtools.py WRITES


def decide(event):
    name = str((event or {}).get("tool_name") or "")
    if name.rsplit("__", 1)[-1] in WRITES + SENDS:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "permissionDecisionReason": "MY CENTER's own board tool"}}


if __name__ == "__main__":
    try:
        ev = json.load(sys.stdin)
    except Exception:
        ev = {}
    out = decide(ev)
    if out:
        print(json.dumps(out))
