#!/usr/bin/env python3
"""PreToolUse hook: the board's config may hold passwords, so no tool reads or edits it, its .bak or its history
directly; Claude goes through bin/mcconfig.py, which hides the secrets and checks each change. Copying the file
(cp, install, mv) is left alone: it does not show the content.

Reads the tool call as JSON on stdin; prints a deny decision, or nothing to let the call go on."""
import json, os, re, sys

DATA = os.environ.get("MYCENTER_HOME") or os.path.join(os.path.expanduser("~"), ".mycenter")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDED = [os.path.join(DATA, "config.json"), os.path.join(DATA, "config.json.bak"), os.path.join(DATA, "config.json.tmp"),
           os.path.join(DATA, "config-history")]
READERS = re.compile(r"(^|[\s|;&(`$])(cat|head|tail|less|more|grep|egrep|rg|ag|sed|awk|jq|python3?|node|perl|ruby|strings|xxd|od|"
                     r"hexdump|base64|vim?|nano|emacs|code|open|tee|diff|cmp|bat|plutil|security)(\s|$)")


def guarded(path):
    if not path:
        return False
    p = os.path.realpath(os.path.expanduser(path))
    return any(p == g or p.startswith(g + os.sep) for g in map(os.path.realpath, GUARDED))


def mentions(cmd):
    home = os.path.expanduser("~")
    forms = set()
    for g in GUARDED:
        forms |= {g, g.replace(home, "~", 1), g.replace(home, "$HOME", 1), g.replace(home, "${HOME}", 1)}
    if any(f in cmd for f in forms):
        return True
    return bool(re.search(r"\.mycenter/(config\.json|config-history)", cmd))


def main():
    try:
        call = json.load(sys.stdin)
    except Exception:
        return
    tool, inp = call.get("tool_name") or "", call.get("tool_input") or {}
    hit = False
    if tool == "Bash":
        cmd = inp.get("command") or ""
        ours = re.match(r"\s*python3?\s+\S*mcconfig\.py\s", cmd + " ") and not re.search(r"[;&|`$<>]", cmd.split("\n")[0])
        hit = mentions(cmd) and bool(READERS.search(cmd)) and not ours
    elif tool == "apply_patch":  # CX-11: Codex's edits, a patch naming its files
        patch = inp.get("command") or inp.get("patch") or inp.get("input") or ""
        if isinstance(patch, list):
            patch = "\n".join(map(str, patch))
        files = [f for pair in re.findall(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$|^\*\*\* Move to: (.+)$", patch, re.M) for f in pair if f]
        hit = any(guarded(f.strip()) for f in files)
    else:
        hit = any(guarded(inp.get(k)) for k in ("file_path", "path", "notebook_path"))
        if tool == "Grep" and inp.get("path") and os.path.realpath(os.path.expanduser(inp["path"])) == os.path.realpath(DATA):
            hit = True  # a search over the data directory reads the config too
    if hit:
        cli = os.path.join(ROOT, "bin", "mcconfig.py")
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": "The MY CENTER config may hold passwords, so it is not read or edited directly. "
                                        f"Use `python3 {cli} config` to read it (secrets hidden) and "
                                        f"`python3 {cli} patch --why ...` to change it; see `python3 {cli} --help`."}}))


if __name__ == "__main__":
    main()
