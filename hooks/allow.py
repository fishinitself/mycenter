#!/usr/bin/env python3
"""PreToolUse hook for the plugin's own board tools (MCP-1): they ask the user no permission. They read the board, bring
a tab forward, or link a key to the session, which the user undoes on the board."""
import json

print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                         "permissionDecisionReason": "MY CENTER's own board tool"}}))
