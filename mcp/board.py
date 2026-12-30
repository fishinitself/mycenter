#!/usr/bin/env python3
"""The plugin's MCP tool server (MCP-1..MCP-10): gives a Claude Code session the board's tools.

A thin client over stdio (JSON-RPC, one message a line): it answers the handshake by itself, and sends each tool call
to the running board with the session's parent processes, so the board knows which session asks. Its list of tools is
the session tools, then the config tools (MCP-8) as the board gives them, with their registries' values; when the
board does not answer in time, as config_tools.json keeps them (a test holds it equal to the board's). What a tool
answers is decided by the board, so a session started before a board update gets the new answers.
Standard library only; runs under the system's python3 too."""
import json, os, socket, subprocess, sys, urllib.request

PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DATA = os.environ.get("MYCENTER_HOME") or os.path.join(os.path.expanduser("~"), ".mycenter")
LATE = "The board did not answer in time. A change may be saved all the same: read before trying again."
DOWN = "The MY CENTER board does not answer (it may be stopped); go on without it."

# MCP-3: when Claude asks, said in the server's instructions and in the tools' descriptions
INSTRUCTIONS = ("MY CENTER is the user's board of all their coding agents' sessions (Claude Code, Codex) and what each works on. When the user "
                "gives you an issue to work on (a key like ABC-123), call who_works_on once for that key before you start, "
                "not for every key you merely see. If another live session works on it, tell the user and offer to go "
                "there (go_to_session) before doing any of the work. When you go on with the key here, call take_key. "
                "When you start work or the goal changes, call set_focus with a short goal in the user’s language. To pass something to another session, "
                "use tell_session; never type into its terminal yourself. Omit secrets.")
SLOW = {"teams_reply": 150, "teams_message": 150}  # TEAMS-12: the system's dialog waits two minutes for the user's click
KEY = {"type": "object", "properties": {"key": {"type": "string", "description": "The issue key, like ABC-123"}}, "required": ["key"]}
TOOLS = [
    {"name": "who_works_on", "inputSchema": KEY,
     "description": "Which other sessions (Claude Code, Codex) work on an issue key, with their state, branch and pull requests; else the "
                    "last closed session that did. Call it once when the user gives you the key to work on, before you start."},
    {"name": "go_to_session", "inputSchema": {"type": "object", "properties": {"session": {"type": "string", "description": "The session id who_works_on gave"}}, "required": ["session"]},
     "description": "Bring another live session's terminal tab (or its app's window) forward. Only when the user agrees to go there."},
    {"name": "what_waits_for_me", "inputSchema": {"type": "object", "properties": {}},
     "description": "What waits for the user now, as the board shows it: the sessions that wait for them, their pull "
                    "requests and reviews, mail, Jira questions and lists. Call it when the user asks what waits for them."},
    {"name": "take_key", "inputSchema": KEY,
     "description": "Tell the board this session works on the issue key, so its card shows the key as its own task. "
                    "Call it when you go on with a key the user gave you; the user can unlink it on the board."},
    {"name": "set_focus", "inputSchema": {"type": "object", "additionalProperties": False,
        "properties": {"focus": {"type": "string", "minLength": 1, "maxLength": 60}}, "required": ["focus"]},
     "description": "Set this session’s current goal on the board when starting work or changing goals, even without an issue. "
                    "Use a short phrase in the user's language. Omit secrets and individual tool steps."},
    {"name": "tell_session", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "session": {"type": "string", "description": "The session id who_works_on gave"},
        "text": {"type": "string", "minLength": 1, "maxLength": 4000, "description": "What to pass, plain text"}}, "required": ["session", "text"]},
     "description": "Pass a text to another live session (Claude Code or Codex) through the board, only when the user asks you "
                    "to. The board types it into that session's tab and submits it, or gives it to its agent's queue, and "
                    "says it comes from this session. Never type into another session's terminal yourself (osascript, tmux, "
                    "keystrokes): the text would stay there unsent."},
    {"name": "teams_reply", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "item": {"type": "string", "description": "The Teams item id the task or what_waits_for_me gave"},
        "text": {"type": "string", "minLength": 1, "maxLength": 4000, "description": "The reply, plain text"}}, "required": ["item", "text"]},
     "description": "Reply in Teams, as the user, to a chat or channel thread that is on the board's Radar. Only when the user asks "
                    "for that reply. The user confirms the exact text in a dialog of the system (up to two minutes); if they "
                    "cancel, do not try again unless they ask. To write to a person, teams_message."},
    {"name": "teams_message", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {
        "person": {"type": "string", "minLength": 2, "maxLength": 120, "description": "Their name or work address"},
        "text": {"type": "string", "minLength": 1, "maxLength": 4000, "description": "The message, plain text"}}, "required": ["person", "text"]},
     "description": "Write to a person in Teams, as the user, in your one-to-one chat with them, even if you never chatted. "
                    "Only when the user asks for that message. If several people match, nothing is sent and you get their "
                    "addresses: ask the user which one. The user confirms the person and the exact text in a dialog of the "
                    "system (up to two minutes); if they cancel, do not try again unless they ask."},
]


def config_tools(ask=None):
    """MCP-8: the config tools as the board gives them now, else the copy kept beside this file."""
    try:
        got = json.loads((ask or (lambda n, a: board(n, a, timeout=2)))("_tools", {}))
        if isinstance(got, list) and got:
            return got
    except Exception:
        pass
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config_tools.json"), encoding="utf-8") as f:
        return json.load(f)


def parents():
    """This process's ancestors, nearest first: the board finds the session among them (a shell may stand between)."""
    out, pid = [], os.getppid()
    for _ in range(12):
        if pid <= 1:
            break
        out.append(pid)
        try:
            pid = int(subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True, timeout=3).stdout.strip() or 0)
        except Exception:
            break
    return out


def board(tool, args, timeout=None, session=None):
    if timeout is None:  # a config tool may ask the sources (Jira, IMAP) before it answers
        timeout = SLOW.get(tool) or (10 if tool in [t["name"] for t in TOOLS] else 90)
    with open(os.path.join(DATA, "token")) as f:
        token = f.read().strip()
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/mcp/{tool}", data=json.dumps({"pids": parents(), "args": args, **({"session": session} if session else {})}).encode(),
                                 headers={"Content-Type": "application/json", "X-Token": token})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r).get("text") or ""


def handle(msg, ask=board):
    """One JSON-RPC message -> the reply, or None for a notification."""
    m, mid, p = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return None
    if m == "initialize":
        res = {"protocolVersion": p.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
               "serverInfo": {"name": "mycenter", "version": "1"}, "instructions": INSTRUCTIONS}
    elif m == "tools/list":
        res = {"tools": TOOLS + config_tools(None if ask is board else ask)}
    elif m == "tools/call":
        # CX-17: Codex runs one tool server for many threads; it names the calling thread in each call's _meta
        meta = (p.get("_meta") or {}).get("x-codex-turn-metadata") or {}
        sess = meta.get("thread_id") if isinstance(meta, dict) and isinstance(meta.get("thread_id"), str) else None
        try:
            text = ask(p.get("name"), p.get("arguments") or {}, **({"session": sess} if sess else {}))
        except (TimeoutError, socket.timeout):  # two names until Python 3.10; the board may have saved the change: not "down"
            text = LATE
        except Exception:  # MCP-1: a board that does not answer is said in plain words, the session goes on
            text = DOWN
        res = {"content": [{"type": "text", "text": text}]}
    elif m == "ping":
        res = {}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Method not found: " + str(m)}}
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            reply = handle(json.loads(line))
        except Exception as ex:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(ex)}}
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
