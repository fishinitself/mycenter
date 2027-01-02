"""CX-4 (#263): what the board reads from a Codex thread's history (its rollout file): the dialogue, the last answer,
whether a turn runs, the tool call that waits for its result. Read incrementally, like Claude's transcripts (core.Index):
the head once (where it started, the first words), then only the new bytes; a long history from its tail."""
import json, mmap, os, re, subprocess, sys, threading, time
from datetime import datetime

from . import core, focus, marks

HEAD = 64 * 1024        # the start: the thread's meta and its first words
# CX-22 (#301): the kinds of Codex's records ("<type>/<payload's type>"), as recorded in tests/recorded/codex/: the
# reader reads these...
HANDLED = {"session_meta/", "turn_context/", "response_item/message", "response_item/function_call",
           "response_item/custom_tool_call", "response_item/function_call_output", "response_item/custom_tool_call_output",
           "event_msg/task_started", "event_msg/task_complete", "event_msg/turn_aborted"}
# ...and passes these by: the model's reasoning, the token counts and limits, the items as the app shows them (their
# texts are in the messages and calls above), messages between agents (a sub-agent's, not the user's or the
# answer), the compactions, the tools and settings a turn had
IGNORED = {"response_item/reasoning", "event_msg/token_count", "token_usage_record/", "event_msg/item_completed",
           "event_msg/raw_response_completed", "event_msg/thread_settings_applied", "world_state/",
           "response_item/agent_message", "inter_agent_communication_metadata/", "response_item/additional_tools",
           "response_item/compaction", "compacted/", "response_item/configuration_update"}
TAIL = 1024 * 1024      # a long history is read from here on the first look
TURN_STALE = 30 * 60    # CX-5: a turn with no write for this long ended without saying so (a crash)


def _ts(rec):
    try:
        return datetime.fromisoformat(rec["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return None


def _text(content, kind):
    text = "\n".join(c.get("text") or "" for c in content or [] if isinstance(c, dict) and c.get("type") == kind).strip()
    return _CHARREF.sub(_char, text)


# #290: the desktop app's composer writes some characters as numeric references (a space before a bold's end as
# &#x20;); the board shows the characters
_CHARREF = re.compile(r"&#(?:x([0-9a-fA-F]{1,6})|([0-9]{1,7}));")


def _char(m):
    try:
        return chr(int(m.group(1), 16) if m.group(1) else int(m.group(2)))
    except (ValueError, OverflowError):
        return m.group(0)


_TURN = re.compile(rb'"type":\s*"(task_started|task_complete|turn_aborted)"')


def turn_before(path, offset, chunk=1 << 20):
    """#290, CX-5: whether a turn was running where the tail starts: the last turn's start or end before `offset`,
    read back from there (a turn can be longer than the tail)."""
    with open(path, "rb") as f:
        end = offset
        while end > 0:
            start = max(0, end - chunk)
            f.seek(start)
            data = f.read(end - start + 64)  # a little past `end`: a mark cut by the chunk's edge
            found = [m for m in _TURN.finditer(data) if start + m.start() < end]
            if found:
                return found[-1].group(1) == b"task_started"
            end = start
    return False


def instructed_before(path, offset):
    """TURN-12 (#453): whether the marks instruction reached the thread before the offset, in a message that is not the
    assistant's. The first look reads the head and the tail; the SessionStart context of a long thread, or of one
    resumed later, lies between them. The token is found as bytes; only the lines that hold it are parsed."""
    token = marks.TOKEN_ANY.encode()
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            i = m.find(token, 0, offset)
            while i >= 0:
                start, end = m.rfind(b"\n", 0, i) + 1, m.find(b"\n", i)
                try:
                    pl = (json.loads(m[start:end if end >= 0 else len(m)]) or {}).get("payload") or {}
                except ValueError:
                    pl = {}
                if pl.get("type") == "message" and pl.get("role") not in (None, "assistant"):
                    return True
                i = m.find(token, (end if end >= 0 else len(m)), offset)
    except (OSError, ValueError):
        pass
    return False


# #844: the blocks Codex itself puts in a user message (its context, a shell command's output, an aborted turn); a
# prompt of mine that starts with a tag of its own (<project>, <task>) is a prompt
_SERVICE = re.compile(r"(?:<(?:environment_context|user_instructions|permissions instructions|INSTRUCTIONS|turn_aborted|"
                      r"user_shell_command|send_user_message_question_reply)[\s>]|# AGENTS\.md instructions)")


def is_service(text):
    """#844: the text is a block Codex added, not words of mine."""
    return bool(_SERVICE.match(text or ""))


def user_text(payload):
    text = _text(payload.get("content"), "input_text")
    return "" if is_service(text) else text


def earlier_subject(path, offset):
    """CARD-38: once on opening a long thread, look back at most eight more tail blocks.
    Read only complete records. Do not copy earlier turns into the live feed or revive their tools."""
    with open(path, "rb") as f:
        end = offset
        carry = b""
        for _ in range(8):
            start = max(0, end - TAIL)
            f.seek(start)
            lines = (f.read(end - start) + carry).split(b"\n")
            carry = lines.pop(0) if start else b""
            for line in reversed(lines):
                if b'"user"' not in line or b'"input_text"' not in line:
                    continue
                try:
                    record = json.loads(line)
                    payload = record.get("payload") or {}
                    if (record.get("type") == "response_item" and payload.get("type") == "message"
                            and payload.get("role") == "user"):
                        text = user_text(payload)
                        if text and not focus.follows(text):
                            return focus.local_subject(text)
                except (ValueError, TypeError, AttributeError):
                    continue
            if not start:
                break
            end = start
    return ""


class Log:
    """The entries of the Codex threads the board looked at, by thread id; nothing is kept on disk."""

    def __init__(self):
        self.entries: dict = {}
        self.state: dict = {}  # id -> {"in_turn", "calls": {call_id: name}, "originator", "parent"}
        self.lock = threading.Lock()

    def update(self, sid, path, rx=None):
        """The entry of one thread, brought up to date with its rollout file; None when there is none."""
        try:
            st = os.stat(path)
        except (OSError, TypeError):
            return None
        e = self.entries.get(sid)
        if e and e.size == st.st_size and e.mtime == st.st_mtime and e.path == path:
            return e
        rx = rx or core.key_re()
        tail_start = 0
        if not e or e.path != path or st.st_size < (e.offset or 0):
            e = core.Entry(id=sid, path=path)
            self.state[sid] = {"in_turn": False, "calls": {}, "originator": None, "parent": None}
            with open(path, "rb") as f:
                head = f.read(HEAD)
            first = head[: head.rfind(b"\n") + 1] if st.st_size > HEAD else head
            for line in first.splitlines():
                self._feed(e, line, rx, head_only=True)
            e.offset = max(0, st.st_size - TAIL) if st.st_size > TAIL else 0
            if e.offset:  # start the tail at a line
                with open(path, "rb") as f:
                    f.seek(e.offset)
                    skip = f.readline()
                e.offset += len(skip)
                tail_start = e.offset
                if not e.marks["on"] and instructed_before(path, e.offset):
                    e.marks["on"] = True
                self.state[sid]["in_turn"] = turn_before(path, e.offset)  # #290: else a long turn looked ended
                if self.state[sid]["in_turn"]:
                    marks.came_in_mid_turn(e.marks)  # TURN-14: a turn it cannot rebuild has no candidate
        with open(path, "rb") as f:
            f.seek(e.offset)
            data = f.read()
        end = data.rfind(b"\n")
        if end >= 0:
            for line in data[: end + 1].splitlines():
                self._feed(e, line, rx)
            e.offset += end + 1
        if tail_start and not e.subject:
            e.subject = earlier_subject(path, tail_start)
            e.subject_at = 0 if e.subject else None
        e.size, e.mtime = st.st_size, st.st_mtime
        with self.lock:
            self.entries[sid] = e
        return e

    def _feed(self, e, line, rx, head_only=False):
        try:
            rec = json.loads(line)
        except ValueError:
            return
        if not isinstance(rec, dict):
            return
        # the times as Claude's transcripts give them: ISO strings, which the page reads (a number was "NaN d")
        s, pl, ts = self.state[e.id], rec.get("payload") or {}, rec.get("timestamp") if _ts(rec) else None
        kind, sub = rec.get("type"), pl.get("type")
        if kind == "session_meta":
            e.cwd = e.cwd or pl.get("cwd")
            e.started_ts = e.started_ts or ts
            s["originator"], s["parent"] = pl.get("originator"), pl.get("parent_thread_id")
            e.branch = e.branch or (pl.get("git") or {}).get("branch")
            return
        if kind == "turn_context":
            e.model, e.effort = pl.get("model") or e.model, pl.get("effort") or e.effort
            return
        if kind == "response_item" and sub == "message":
            role = pl.get("role")
            raw = "\n".join(c.get("text") or "" for c in pl.get("content") or [] if isinstance(c, dict))
            if role != "assistant" and marks.TOKEN_ANY in raw:  # TURN-12: the SessionStart hook's context, as Codex adds it
                marks.instructed(e.marks, raw)
                return
            if role == "user" and marks.REPAIR_PREFIX in raw:  # however Codex wraps its hook prompt  # TURN-15: the Stop hook's request, not my words
                marks.stop_hook(e.marks, raw.strip())
                return
            if role == "user":
                text = user_text(pl)
                if not text:  # the context Codex adds (<environment_context>, instructions)
                    return
                e.first_prompt = e.first_prompt or text[:300]
                if head_only:
                    return
                e.record_prompt(text, ts)
                marks.drop(e.marks)
                e._add_keys(text, rx)
                e._turn("you", text, ts)
            elif role == "assistant" and not head_only:
                text = _text(pl.get("content"), "output_text")
                raw = "\n".join(c.get("text") or "" for c in pl.get("content") or [] if isinstance(c, dict) and c.get("type") == "output_text").strip()
                if raw and pl.get("phase") != "commentary":  # TURN-14: a final answer, as written (no entity decoded)
                    marks.answer(e.marks, raw, ts)
                if text and not marks.repairing(e.marks):  # TURN-15: a repair is not the session's last words
                    e.visible_reply = True
                    e.last_text, e.last_text_ts = text, ts
                if text:
                    e._add_keys(text, rx)
                    e._turn("claude", text, ts)  # the agent's words; the card calls them the agent's
        elif head_only:
            return
        elif kind == "response_item" and sub in ("custom_tool_call", "function_call"):
            e.visible_reply = False
            s["calls"][pl.get("call_id")] = pl.get("name")
            e.pending_tool = pl.get("name")
            marks.drop(e.marks)
        elif kind == "response_item" and sub in ("custom_tool_call_output", "function_call_output"):
            s["calls"].pop(pl.get("call_id"), None)
            e.pending_tool = next(reversed(s["calls"].values()), None)
        elif kind == "event_msg" and sub == "task_started":
            e.visible_reply = False
            marks.turn_started(e.marks, pl.get("turn_id"))
            s["in_turn"] = True
        elif kind == "event_msg" and sub in ("task_complete", "turn_aborted"):
            s["in_turn"], s["calls"], e.pending_tool = False, {}, None
            marks.turn_ended(e.marks, pl.get("turn_id"), pl.get("last_agent_message"), ts, failed=sub == "turn_aborted" or bool(pl.get("error")))
            if sub == "turn_aborted":
                e.visible_reply = False
            elif pl.get("last_agent_message") and not marks.repairing(e.marks):
                e.visible_reply = True
                if pl["last_agent_message"] != e.last_text:  # TURN-1 (#459): the completion repeating the message keeps its time
                    e.last_text, e.last_text_ts = pl["last_agent_message"], ts
        if ts:
            e.last_ts = ts

    def in_turn(self, sid, now=None):
        """CX-5: a turn runs: it started and did not end, and the file was written lately."""
        e, s = self.entries.get(sid), self.state.get(sid) or {}
        return bool(e and s.get("in_turn") and (now or time.time()) - (e.mtime or 0) < TURN_STALE)

    def meta(self, sid):
        return self.state.get(sid) or {}


LOG = Log()


def cli_ttys():
    """CX-6: the terminals of Codex's command line sessions: [(pid, tty, cwd, started)], the desktop app's own
    processes and app-servers left out. macOS and Linux; nothing on Windows."""
    if os.name == "nt":
        return []
    try:
        out = subprocess.run(["ps", "-axo", "pid=,tty=,etime=,command="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        parts = line.split(None, 3)
        if len(parts) < 4 or parts[1] in ("??", "?", "-"):
            continue
        cmd = parts[3]
        exe = cmd.split()[0]
        if os.path.basename(exe) != "codex" or " app-server" in cmd or " exec" in cmd:
            continue
        found.append((int(parts[0]), "/dev/" + parts[1] if not parts[1].startswith("/") else parts[1], cmd, core._etime(parts[2])))
    out_ = []
    for pid, tty, cmd, age in found:
        out_.append((pid, tty, _cwd(pid), time.time() - age if age is not None else None, cmd))
    return out_


def _cwd(pid):
    if sys.platform.startswith("linux"):
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            return None
    try:
        out = subprocess.run(["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return next((x[1:] for x in out.splitlines() if x.startswith("n")), None)


def past_folders(home, limit=2000):
    """CX-20: the folders Codex's past threads worked in, with how many each, for a first setup's suggestions (as
    Claude's past sessions give theirs): only the first record of each history (its meta), the newest `limit` ones;
    the board's own threads and subagents' left out. home: Codex's (CODEX_HOME)."""
    import collections, glob
    out: collections.Counter = collections.Counter()
    files = sorted(glob.glob(os.path.join(home, "sessions", "*", "*", "*", "rollout-*.jsonl")), reverse=True)[:limit]
    for p in files:
        try:
            with open(p, encoding="utf-8") as f:
                rec = json.loads(f.readline())
        except (OSError, ValueError):
            continue
        m = (rec.get("payload") or {}) if rec.get("type") == "session_meta" else {}
        from .history import CODEX_FOR_AGENT, CODEX_OWN  # CX-3 (#492): a thread run for another agent's session is not mine
        if m.get("cwd") and not str(m.get("originator") or "").startswith(CODEX_OWN + CODEX_FOR_AGENT) and not m.get("parent_thread_id"):
            out[m["cwd"]] += 1
    return out
