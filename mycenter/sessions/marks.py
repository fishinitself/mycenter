"""The turn's mark (TURN-11..TURN-16, #395, #403, #601): an answer's last paragraph opens with 👉, 💡, ✅, ⏳ or 👥.

One parser for the hooks and every reader, on the answer as written: before clipping, entity decoding or Markdown
rendering. Nothing decides by it yet (#395 step 4): the readers keep what it gives in shadow."""
import json
import re

MARKS = ("👉", "💡", "✅", "⏳", "👥")
TOKEN = "mycenter-marks/3"  # TURN-12: the instruction's token in the SessionStart context; its version (#607)
TOKEN_ANY = "mycenter-marks/"  # any version: the session was told
REPAIR_PREFIX = "MY CENTER mark:"  # TURN-15: the Stop hook's request for a mark
_VS = "\ufe0e\ufe0f"
_BIDI = "\u200e\u200f\u061c\u2066\u2067\u2068\u2069"
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")


def _tone(c):
    return 0x1F3FB <= ord(c) <= 0x1F3FF


def _blocks(text):
    """The answer's blocks in order: ("text", lines) for a paragraph, ("code", lines) for a fenced block (an unclosed
    fence runs to the end); blank lines outside a fence end a paragraph, inside one they do not."""
    out, para, fence = [], [], None
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if fence:
            out[-1][1].append(line)
            m = _FENCE.match(line)
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) and not line[m.end():].strip():
                fence = None
            continue
        m = _FENCE.match(line)
        if m:
            if para:
                out.append(("text", para))
                para = []
            fence = m.group(1)
            out.append(("code", [line]))
        elif line.strip():
            para.append(line)
        elif para:
            out.append(("text", para))
            para = []
    if para:
        out.append(("text", para))
    return out


def _lead(line):
    """The mark that opens a line, and where its words start: (mark, index) or None (TURN-13)."""
    s = line.lstrip(_BIDI)
    if not s or s[0] not in MARKS:
        return None
    i = 1
    if i < len(s) and s[i] in _VS:
        i += 1
    if s[0] == "👉" and i < len(s) and _tone(s[i]):
        i += 1
    if i < len(s) and s[i] not in " \t":
        return False  # another modifier, a ZWJ, a letter: no mark
    return s[0], len(line) - len(s) + i


def is_exact(text):
    """TURN-16: exact output, which has neither a mark nor a question: JSON, or one fenced block and nothing else."""
    t = (text or "").strip()
    if not t:
        return False
    try:
        json.loads(t)  # any JSON value, a string too: its "?" asks nothing
        return True
    except ValueError:
        pass
    b = _blocks(t)
    return len(b) == 1 and b[0][0] == "code"


def parse(text):
    """The answer's mark and its words: (mark, words) or None (TURN-13). Only the last non-empty block counts, and
    only a paragraph whose first line opens with one mark and a space; exact output has none."""
    if not text or is_exact(text):
        return None
    blocks = _blocks(text)
    if not blocks or blocks[-1][0] != "text":
        return None
    lines = [ln.rstrip() for ln in blocks[-1][1]]
    if lines[0][:1] in " \t":  # indented: code, not prose
        return None
    lead = _lead(lines[0])
    if not lead:
        return None
    if any(_lead(ln) is not None for ln in lines[1:]):
        return None  # two marks in one paragraph
    mark, i = lead
    words = "\n".join([lines[0][i:].strip()] + lines[1:]).strip()
    return (mark, words) if words else None


# TURN-12, TURN-14, TURN-15: the current turn's candidate as a reader keeps it, a plain dict (it is saved in the
# index, never sent to the page): whether the instruction has reached the session (on), the candidate (c) and, while a
# repair is asked for or given, the answer it marks (orig), Codex's running turn (turn) and whether the reader came in
# in the middle of one (blind). A candidate is parsed when it comes, on its whole text: {at, id, on (the instruction
# had reached the session then), mark, words, exact, tail (the text's end, for a record of the same message), cut}.
CAP = 20_000
WORDS = 2_000


def state():
    return {"on": False, "c": None, "asked": False, "orig": None, "turn": None, "blind": False}


def instructed(st, content):
    """A SessionStart context: the instruction reaches the session when it holds the token (answers from before it
    stay unmarked, TURN-12)."""
    if TOKEN_ANY in (content or ""):
        st["on"] = True


def drop(st):
    """A genuine prompt, an interruption, a tool call, a failure, a message the board queued: no candidate."""
    st.update(c=None, asked=False, orig=None)


def answer(st, text, at, mid=None):
    """Assistant text: one message's records join; a later answer replaces the candidate, marked or not; the answer
    after the hook's request is the repair, and the answer it marks stays (TURN-15)."""
    if st["blind"]:
        return
    c = st["c"]
    if c is not None and mid and mid == c["id"]:
        full, cut, at = c["tail"] + "\n\n" + text, c["cut"], c["at"]
    else:
        full, cut = text, False
        if st["asked"]:
            st["asked"] = False
        else:
            st["orig"] = None
    p = None if cut else parse(full)
    st["c"] = {"at": at, "id": mid, "on": st["on"], "mark": p and p[0], "words": p and p[1][:WORDS],
               "exact": not cut and is_exact(full), "tail": full[-CAP:], "cut": cut or len(full) > CAP}


def stop_hook(st, reason):
    """The Stop hook blocked the stop: its request for a mark, after an answer, makes the next answer a repair (one a
    turn); anything else (a message the board queued) is a new turn."""
    if (reason or "").startswith(REPAIR_PREFIX) and st["c"] is not None and not st["asked"] and st["orig"] is None:
        st.update(asked=True, orig={**st["c"], "tail": ""}, c=None)
    else:
        drop(st)


def turn_started(st, turn=None):
    """Codex's task_started: a new turn, the reader sees it from its start; the continuation the Stop hook asked for
    keeps the answer it is to mark."""
    if not st["asked"]:
        drop(st)
    st.update(turn=turn, blind=False)


def repairing(st):
    """The candidate is a repair (TURN-15): the answer it marks stays the session's last words and their time, so the
    board's decisions until #395 step 4 see the original answer, not the mark."""
    return st["orig"] is not None and st["c"] is not None


def turn_ended(st, turn, text, at, failed=False):
    """Codex's task_complete: its last message is the turn's answer, if the completion is of the running turn and did
    not fail; an aborted or failed turn has none."""
    if failed:
        drop(st)
    elif not st["blind"] and text and not (turn and st["turn"] and turn != st["turn"]):
        answer(st, text, at)
    st["turn"] = None


def came_in_mid_turn(st):
    """The reader starts at a file's tail inside a turn: it cannot rebuild it, so no candidate until the next one."""
    drop(st)
    st["blind"] = True


def result(st):
    """The turn's mark in shadow: None with no candidate, else {on, mark, words, since, repaired, exact}. A mark counts
    only if the instruction had reached the session when the answer came; a repair's time is the answer's it marks; a
    bare repair leaves that answer unmarked (TURN-6 reads it)."""
    if st["asked"] and st["orig"] is not None:  # asked, not answered yet: the answer as it is
        c, repaired = st["orig"], False
    elif st["c"] is None:
        return None
    else:
        c, repaired = st["c"], st["orig"] is not None
    mark = c["mark"] if c["on"] else None
    if repaired and not mark:
        c = st["orig"]
    return {"on": c["on"], "mark": mark, "words": c["words"] if mark else None, "since": st["orig"]["at"] if repaired else c["at"],
            "repaired": repaired, "exact": c["exact"]}


# The hooks' words (TURN-11, TURN-15): the instruction a session gets at its start, and the Stop hook's request.
INSTRUCTION = (
    "MY CENTER (" + TOKEN + "): end every answer to the user with one last paragraph that starts with a mark, a space "
    "and a short sentence in the user's language:\n"
    "👉 a decision or an action of the user is outstanding and blocks the work; say what it is (\"👉 Merge #12 now or "
    "wait for the review?\").\n"
    "💡 the work is done, and you offer an optional next step; silence is fine.\n"
    "✅ the work is done.\n"
    "⏳ the work waits for a process: a build, a pipeline, a deploy, a run (if the user owes something too, use 👉).\n"
    "👥 the work waits for another person: a review, a colleague's or a customer's answer; say whom and what (if the "
    "user owes something too, use 👉).\n"
    "The mark says what the work waits for, not how you watch it: a review or an approval you poll in the background "
    "is 👥, a build you watch is ⏳.\n"
    "The mark is the paragraph's first character: not in a list, a heading, a quote or code. One mark per answer. "
    "Leave it out where the user asked for exact output (JSON, a patch, a literal, no emoji, a machine format), and "
    "in subagents.")
# TURN-12a (#607): a session told an older instruction gets this one with its first prompt after a change
REFRESH = "MY CENTER: the instruction about marks has changed; from now on follow this one, not the earlier one.\n" + INSTRUCTION
REPAIR = (REPAIR_PREFIX + " your answer ended without its mark. Reply with only one short paragraph that starts with "
          "👉, 💡, ✅, ⏳ or 👥 and says it, as the instruction asks; repeat nothing, use no tool.")


def words():
    """TURN-12b (#665): the instruction's words and version as this board has them, for the hooks of any plugin version:
    a session's process keeps the hooks of the plugin it started with, and the running board is the newest."""
    return {"token": TOKEN, "instruction": INSTRUCTION, "refresh": REFRESH, "repair": REPAIR}


def read(agent, records=None, message=None):
    """TURN-12b (#665): the turn's mark, read by the board for a Stop hook of any version: Claude's transcript tail as
    records, Codex's last answer as text."""
    if agent == "claude":
        return result(claude_turn(records or []))
    st = state()
    st["on"] = True
    if message:
        answer(st, message, None)
    return result(st)


def human(rec):
    """A Claude record the user typed (as core's _is_human: not meta, not a tool result, not a command echo)."""
    if rec.get("isMeta") or rec.get("isSidechain") or rec.get("isCompactSummary") or rec.get("type") != "user":
        return False
    c = (rec.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    t = (c or "").strip() if isinstance(c, str) else ""
    return bool(t) and not t.startswith("<")


def claude_turn(records):
    """The Stop hook's view of a Claude transcript's tail: the tracker fed with its records, as the reader feeds it."""
    st = state()
    st["on"] = True
    for rec in records:
        if rec.get("isSidechain"):
            continue
        t = rec.get("type")
        if t == "attachment":
            a = rec.get("attachment") or {}
            if a.get("hookEvent") == "Stop" and a.get("type") == "hook_blocking_error":
                stop_hook(st, (a.get("blockingError") or {}).get("blockingError"))
            elif a.get("hookEvent") == "StopFailure":
                drop(st)
        elif human(rec):
            drop(st)
        elif t == "assistant":
            msg = rec.get("message") or {}
            for b in msg.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    drop(st)
                elif b.get("type") == "text" and b.get("text", "").strip():
                    if msg.get("model") == "<synthetic>" or rec.get("isApiErrorMessage"):
                        drop(st)
                    else:
                        answer(st, b["text"], rec.get("timestamp"), msg.get("id") or rec.get("uuid"))
    return st
