#!/usr/bin/env python3
"""The plugin's Stop hook: gives a Claude app session the text queued for it on the board, as its turn ends.

Nothing can be typed into an app session from outside, so the board queues the text (a question about a PR, a mail, a
Jira question) while the session is busy; here the board hands it over and drops it from its queue, and the hook
blocks the stop with the text as the reason, so Claude goes on with it. Runs only in app sessions (a terminal
session's queue is typed into its tab), never when the stop already comes from a hook's continuation, and prints
nothing when there is nothing queued or the board does not answer."""
import json, os, sys, urllib.request

PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DATA = os.environ.get("MYCENTER_HOME") or os.path.join(os.path.expanduser("~"), ".mycenter")


def main():
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "claude-desktop":
        return
    inp = json.load(sys.stdin)
    if inp.get("stop_hook_active") or not inp.get("session_id"):
        return
    with open(os.path.join(DATA, "token")) as f:
        token = f.read().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/hook/stop", data=json.dumps({"sid": inp["session_id"]}).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": token})
    with urllib.request.urlopen(req, timeout=2) as r:
        texts = json.load(r).get("texts") or []
    if texts:
        print(json.dumps({"decision": "block", "reason": "The user sent this from MY CENTER while you were working; "
                          "treat it as their next message:\n\n" + "\n\n".join(texts)}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
