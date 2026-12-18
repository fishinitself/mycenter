"""The end of a session's conversation as text, for the helper model that writes its recap (REC-1, CX-13): Claude's
transcript and Codex's rollout, each read its own way."""
import json, os, re

from . import core

TAIL = 6000  # characters of the conversation's end a recap reads


def _did(content):
    """What Claude's tool calls of a message did, in the words it gave them (a call's description; the file's name for an
    edit); never their commands nor results: [(the call's id, words)]."""
    out = []
    for b in content if isinstance(content, list) else []:
        inp = b.get("input") if isinstance(b, dict) and b.get("type") == "tool_use" else None
        if not isinstance(inp, dict):
            continue
        if isinstance(inp.get("description"), str) and inp["description"].strip():
            out.append((b.get("id"), re.sub(r"\s+", " ", inp["description"]).strip()[:100]))
        elif b.get("name") in ("Edit", "Write", "NotebookEdit"):
            path = inp.get("file_path") or inp.get("notebook_path")
            if isinstance(path, str) and path:
                out.append((b.get("id"), b["name"] + " " + os.path.basename(path)[:80]))
    return out


def _did_line(calls, chars=800, head="Claude did: "):
    """One line of what was done between two texts, oldest first; of a long work, its latest."""
    steps = [x for i, (_, x) in enumerate(calls) if not i or x != calls[i - 1][1]]
    text = "; ".join(steps)
    return head + (text if len(text) <= chars else "…" + text[-chars:])


def claude(path, chars=TAIL):
    """The end of a session's conversation as text: the user's prompts, Claude's texts and, between them, what its tool
    calls did in its own words, newest last, about chars long (commands, results and side chains left out)."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 1_500_000))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    out: list = []
    did: list = []
    ended = set()  # the calls that gave their result: the others still run
    for line in raw:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("isSidechain"):
            continue
        if rec.get("type") == "user":
            got = rec.get("message", {}).get("content")
            ended.update(b.get("tool_use_id") for b in (got if isinstance(got, list) else []) if isinstance(b, dict))
        if rec.get("type") == "user" and core._is_human(rec):
            if did:
                out.append(_did_line(did))
                did = []
            out.append("User: " + core._text_of(rec.get("message", {}).get("content")).strip())
        elif rec.get("type") == "assistant":
            content = rec.get("message", {}).get("content")
            t = core._text_of(content).strip()
            if t:
                if did:
                    out.append(_did_line(did))
                    did = []
                out.append("Claude: " + t)
            did += _did(content)
    over = [x for x in did if x[0] in ended]
    if over:
        out.append(_did_line(over))
    if len(over) < len(did):
        out.append(_did_line([x for x in did if x[0] not in ended], head="Claude is doing now, not finished: "))
    text = "\n\n".join(re.sub(r"\n{3,}", "\n\n", x) for x in out)
    return text[-chars:]


def _codex_text(content, kind):
    return "\n".join(b.get("text") or "" for b in content or [] if isinstance(b, dict) and b.get("type") == kind).strip()


def codex(path, chars=TAIL):
    """CX-13: the end of a Codex rollout as text: the user's prompts (not the context Codex adds), Codex's texts and,
    between them, the tools it called, newest last."""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 1_500_000))
            raw = f.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return ""
    out: list = []
    did: list = []
    for line in raw:
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        pl = rec.get("payload") if isinstance(rec, dict) else None
        if rec.get("type") != "response_item" or not isinstance(pl, dict):
            continue
        sub = pl.get("type")
        if sub == "message" and pl.get("role") in ("user", "assistant"):
            user = pl["role"] == "user"
            t = _codex_text(pl.get("content"), "input_text" if user else "output_text")
            if not t or (user and t.startswith("<")):
                continue
            if did:
                out.append(_did_line(did, head="Codex did: "))
                did = []
            out.append(("User: " if user else "Codex: ") + t)
        elif sub in ("function_call", "custom_tool_call"):
            did.append((pl.get("call_id"), str(pl.get("name") or "tool")[:80]))
    if did:
        out.append(_did_line(did, head="Codex did: "))
    text = "\n\n".join(re.sub(r"\n{3,}", "\n\n", x) for x in out)
    return text[-chars:]
