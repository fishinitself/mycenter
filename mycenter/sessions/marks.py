"""The turn's mark (TURN-11..TURN-16, #395, #403): an answer's last paragraph opens with 👉, 💡, ✅ or ⏳.

One parser for the hooks and every reader, on the answer as written: before clipping, entity decoding or Markdown
rendering. Nothing decides by it yet (#395 step 4): the readers keep what it gives in shadow."""
import json
import re

MARKS = ("👉", "💡", "✅", "⏳")
TOKEN = "mycenter-marks/1"  # TURN-12: the instruction's token in the SessionStart context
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
        if isinstance(json.loads(t), (dict, list)):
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
# index): whether the instruction reached the session (on), the final answer (text, at, id: one message's text
# records join), and while a repair is asked for or given, the answer it marks (orig, orig_at).
CAP = 20_000  # an answer's text kept: its end, where the mark is


def state():
    return {"on": False, "text": None, "at": None, "id": None, "asked": False, "orig": None, "orig_at": None}


def instructed(st, content):
    """A SessionStart context: the instruction reached the session when it holds the token."""
    if TOKEN in (content or ""):
        st["on"] = True


def drop(st):
    """A genuine prompt, an interruption, a tool call, a message the board queued: no candidate."""
    st.update(text=None, at=None, id=None, asked=False, orig=None, orig_at=None)


def answer(st, text, at, mid=None):
    """Assistant text: one message's records join; a later answer replaces the candidate, marked or not; the answer
    after the hook's request is the repair, and the answer it marks stays (TURN-15)."""
    if st["text"] is not None and mid and mid == st["id"]:
        st["text"] = (st["text"] + "\n\n" + text)[-CAP:]
        return
    if st["asked"]:
        st["asked"] = False
    else:
        st["orig"] = st["orig_at"] = None
    st.update(text=text[-CAP:], at=at, id=mid)


def stop_hook(st, reason):
    """The Stop hook blocked the stop: its request for a mark, after an answer, makes the next answer a repair;
    anything else (a message the board queued) is a new turn."""
    if (reason or "").startswith(REPAIR_PREFIX) and st["text"] is not None and not st["asked"] and st["orig"] is None:
        st.update(asked=True, orig=st["text"][-4000:], orig_at=st["at"], text=None, id=None)
    else:
        drop(st)


def result(st):
    """The turn's mark in shadow: None with no candidate, else {on, mark, words, since, repaired}. A mark counts only
    where the instruction reached; a repair's time is the answer's it marks; a bare repair leaves that answer
    unmarked (TURN-6 reads it)."""
    if st["asked"] and st["orig"] is not None:  # asked, not answered yet: the answer as it is
        text, at, repaired = st["orig"], st["orig_at"], False
    elif st["text"] is None:
        return None
    else:
        text, at, repaired = st["text"], st["at"], st["orig"] is not None
    p = parse(text) if st["on"] else None
    if repaired and not p:
        text, at = st["orig"], st["orig_at"]
    return {"on": st["on"], "mark": p and p[0], "words": p and p[1], "since": st["orig_at"] if repaired else at,
            "repaired": repaired, "exact": is_exact(text)}
