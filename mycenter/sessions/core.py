"""Claude Code sessions: the live registry (~/.claude/sessions) and an incremental transcript index."""
import glob, hashlib, json, os, re, subprocess, threading, time, traceback
from typing import Any

from ..settings import config as cfgmod
from ..settings.config import CLAUDE_HOME, DATA, HOME  # noqa: F401  HOME: others read it as core.HOME
from ..services import issuekeys
from . import appstore, focus, marks

CLAUDE = CLAUDE_HOME


def config():
    return cfgmod.get()


class Rx:
    """Patterns for what we pick out of transcripts; they depend on the config."""
    def __init__(self):
        self.keys, self.pr, self.tc = issuekeys.key_re(), cfgmod.pr_re(), cfgmod.tc_re()


def key_re():
    return Rx()


def index_version():
    """The index is rebuilt when the extraction rules change (version bump or the config they depend on)."""
    c = config()
    return json.dumps([19, issuekeys.effective_prefixes(), sorted(issuekeys.ignored()), (cfgmod.source("bitbucket", c) or {}).get("url"), [tc.get("url") for tc in cfgmod.sources("teamcity", c)]])


TURNS, TURN_HEAD, TURN_TAIL = 16, 300, 300  # CARD-34: the dialogue's tail on a card: its last lines, each cut short
SEARCH_CAP = 40_000  # chars of user prompts kept per session for search

# M-1: a write to an issue in a tracker's REST API (Jira, Service Desk): the issue itself, or its comments, transitions, ...
_ISSUE_URL = re.compile(r"/rest/api/(?:2|3|latest)/issue(?:/([A-Z][A-Z0-9]+-\d+))?(/[a-z]+)?")
_KEY = re.compile(r"[A-Z][A-Z0-9]+-\d+")
_PASTE_TAG = re.compile(r"</?pasted_content\b[^>]*>")
PROMPTS_KEEP = 8  # ASG-19: the last prompts an entry knows by their text's key


def prompt_key(text):
    """ASG-19 (#719): a prompt's key, alike for the text handed to a session and the prompt its log holds: the whole
    text (before any cut), a paste's wrapper dropped, white space as one space."""
    return hashlib.sha256(" ".join(_PASTE_TAG.sub(" ", str(text)).split()).encode("utf-8", "replace")).hexdigest()[:16]


def tool_brief(inp):
    """CARD-4: what a tool runs on, in a few words: a command's first line, a file's name, a pattern, a link, a task."""
    inp = inp if isinstance(inp, dict) else {}
    for k in ("command", "file_path", "notebook_path", "pattern", "url", "query", "description", "prompt"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            v = os.path.basename(v) if k in ("file_path", "notebook_path") else v.strip().splitlines()[0]
            return v[:140]
    return None


def issue_writes(name, inp):
    """M-1: the issue keys a tool call writes to (creates, edits, comments on, moves), and whether it creates an issue
    (its key then comes in the call's result). A curl that sends data or names POST, PUT or DELETE writes; one that
    only reads (GET) does not. A tracker tool of an MCP server writes when its name says so."""
    keys, creates, inp = [], False, inp if isinstance(inp, dict) else {}
    if name == "Bash":
        for part in re.split(r"&&|\|\||;|\n", inp.get("command") or ""):
            if "curl" not in part or not re.search(r"-X\s*['\"]?(?:POST|PUT|DELETE)|--request\s+['\"]?(?:POST|PUT|DELETE)|\s(?:-d|--data(?:-raw|-binary)?|--json)[\s=]", part):
                continue
            for m in _ISSUE_URL.finditer(part):
                if m[1]:
                    keys.append(m[1])
                elif not m[2]:
                    creates = True
    elif re.search(r"jira|atlassian", name or "", re.I) and re.search(r"create|edit|update|add|transition|comment", name or "", re.I):
        keys = [v for f in ("issueIdOrKey", "issueKey", "key") if isinstance(v := inp.get(f), str) and _KEY.fullmatch(v)]
        creates = "create" in (name or "").lower() and not keys
    return keys, creates


def _text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _is_human(rec):
    """A prompt typed by the user (not a tool result, not meta, not a slash-command echo)."""
    if rec.get("isMeta") or rec.get("isSidechain") or rec.get("isCompactSummary"):  # a compaction summary is not typed by the user
        return False
    c = rec.get("message", {}).get("content")
    if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
        return False
    t = _text_of(c).strip()
    return bool(t) and not t.startswith("<")


def clip_text(text, head=1500, tail=1500):
    """Claude's last text as the cards need it (CARD-5): its start, where the result is, and its end, where a question
    is; a long one keeps both, the middle cut at a paragraph's start."""
    t = (text or "").strip()
    if len(t) <= head + tail:
        return t
    end = t[-tail:]
    cut = end.find("\n\n")
    return t[:head].rstrip() + "\n\n…\n\n" + (end[cut + 2:] if 0 <= cut < tail // 2 else end).lstrip()


class Entry:
    """What we know about one transcript; updated incrementally from new bytes only."""
    FIELDS = ("id", "path", "offset", "size", "mtime", "cwd", "branch", "title", "ai_title", "color",
              "first_prompt", "last_prompt", "last_text", "last_text_ts", "away", "away_ts",
              "pending_tool", "last_ts", "started_ts", "keys", "prs", "tc", "search", "n_prompts",
              "model", "effort", "perm_mode", "ctx", "version", "pr_links", "first_cmd", "wrote", "pending_input",
              "last_prompt_ts", "turns", "agent", "subject", "subject_at", "visible_reply", "marks", "bg_waits", "wake",
              "prompts")
    # the fields, for the type checker (__init__ sets them in a loop)
    id: Any; path: Any; offset: Any; size: Any; mtime: Any; cwd: Any; branch: Any; title: Any; ai_title: Any; color: Any
    first_prompt: Any; last_prompt: Any; last_text: Any; last_text_ts: Any; away: Any; away_ts: Any; pending_tool: Any
    last_ts: Any; started_ts: Any; keys: Any; prs: Any; tc: Any; search: Any; n_prompts: Any; model: Any; effort: Any
    perm_mode: Any; ctx: Any; version: Any; pr_links: Any; first_cmd: Any; wrote: Any; pending_input: Any; last_prompt_ts: Any
    turns: Any; subject: Any; subject_at: Any; visible_reply: Any
    marks: Any  # TURN-12, TURN-14, TURN-15 (#403): the turn's candidate and its mark, in shadow (nothing decides by it yet)
    agent: Any  # None for the default agent's transcripts, else its name (AG-1)
    bg_waits: Any  # M-0b (#581): the background tasks it started and that have not ended, [{id, what, ts}], newest first
    wake: Any  # M-0b (#581): the wake-up it scheduled for itself, {what, until} (epoch seconds), or None
    prompts: Any  # ASG-19 (#719): its last prompts as [[ts, key]], newest first: an assignment knows its own by the key

    def __init__(self, **kw):
        for f in self.FIELDS:
            setattr(self, f, kw.get(f))
        self.offset = self.offset or 0
        self.keys = self.keys or []
        self.prs = self.prs or []
        self.tc = self.tc or []
        self.pr_links = self.pr_links or []  # PRs Claude created or worked on in this session (pr-link records)
        self.wrote = self.wrote or []  # M-1: the issues it created or changed in their tracker, most recent first
        self._creating = set()  # the calls that create an issue, until their result names it
        self.search = self.search or ""
        self.n_prompts = self.n_prompts or 0
        self.marks = self.marks or marks.state()
        self.turns = self.turns or []  # CARD-34: the dialogue's tail, [{who: you|claude, text, ts}], oldest first
        self.bg_waits = self.bg_waits or []
        self._bg_calls = {}  # M-0b: a background call's id -> what it said it does, until its result names the task

    def record_prompt(self, text, ts, limit=None):
        self.n_prompts += 1
        self.prompts = ([[ts, prompt_key(text)]] + (self.prompts or []))[:PROMPTS_KEEP]  # ASG-19: the whole text's key
        self.last_prompt, self.last_prompt_ts = text[:limit], ts
        self.visible_reply = False
        if not focus.follows(text):
            self.subject = focus.local_subject(text)
            self.subject_at = self.n_prompts

    def _turn(self, who, text, ts):
        """CARD-34: one line of the dialogue; each of Claude's words in a turn is a line of its own (a live feed of the
        turn). The tail keeps TURNS lines and my last words among them, however long Claude's turn after them is."""
        item = {"who": who, "text": clip_text(text, TURN_HEAD, TURN_TAIL), "ts": ts}
        turns = self.turns + [item]
        if len(turns) > TURNS:
            mine = max((i for i, t in enumerate(turns) if t["who"] == "you"), default=-1)
            tail = turns[-TURNS:]
            if 0 <= mine < len(turns) - TURNS:  # my last words would go: they stay, the oldest of Claude's after them go
                tail = [turns[mine]] + turns[-(TURNS - 1):]
            turns = tail
        self.turns = turns

    def to_dict(self):
        """What the board passes on: the tracker stays in the index (#403); the turn's mark goes on as turn_mark."""
        return {**{f: getattr(self, f) for f in self.FIELDS if f != "marks"}, "turn_mark": turn_mark(self.marks),
                "unanswered": unanswered(self.marks)}

    def to_index(self):
        return {f: getattr(self, f) for f in self.FIELDS}

    def _add_urls(self, text, rx):
        for r, lst, cap in ((rx.pr, self.prs, 8), (rx.tc, self.tc, 8)):
            if r is None:
                continue
            for u in r.findall(text or ""):
                if u in lst:
                    lst.remove(u)
                lst.insert(0, u)
            del lst[cap:]

    def _add_keys(self, text, rx):
        self._add_urls(text, rx)
        for k in rx.keys.findall(text or ""):
            if k in self.keys:
                self.keys.remove(k)
            self.keys.insert(0, k)  # most recent first
        del self.keys[12:]

    def _wrote(self, key, rx):
        if not rx.keys.fullmatch(key):  # only the keys of the trackers the board knows (a test's ABC-1 is not one)
            return
        if key in self.wrote:
            self.wrote.remove(key)
        self.wrote.insert(0, key)
        del self.wrote[20:]
        self._add_keys(key, rx)

    def _task_ended(self, text):
        """M-0b (#581): a task notification ends the background task it names (completed, failed, stopped)."""
        text = (text or "").strip() if isinstance(text, str) else ""
        if not text.startswith("<task-notification>"):
            return
        m, st = re.search(r"<task-id>([\w-]+)</task-id>", text), re.search(r"<status>(\w+)</status>", text)
        if m and (not st or st[1] != "running"):
            self.bg_waits = [w for w in self.bg_waits if w["id"] != m[1]]

    def _waits_from(self, b, rec, ts):
        """M-0b (#581): a call's result that says its command runs in the background: the task waits until it ends."""
        tid = (rec.get("toolUseResult") or {}).get("backgroundTaskId") if isinstance(rec.get("toolUseResult"), dict) else None
        what = self._bg_calls.pop(b.get("tool_use_id"), None)
        if tid and what is not None:
            self.bg_waits = [{"id": tid, "what": what, "ts": ts}] + [w for w in self.bg_waits if w["id"] != tid][:BG_KEEP - 1]

    def feed(self, rec, rx):
        t = rec.get("type")
        ts = rec.get("timestamp")
        if t == "queue-operation" and rec.get("operation") == "enqueue":
            self._task_ended(rec.get("content"))
        elif t == "attachment" and (rec.get("attachment") or {}).get("type") == "queued_command":
            self._task_ended(rec["attachment"].get("prompt"))
        if ts:
            self.last_ts = ts
            self.started_ts = self.started_ts or ts
        if rec.get("version"):
            self.version = rec["version"]
        if rec.get("permissionMode"):
            self.perm_mode = rec["permissionMode"]
        if rec.get("cwd"):
            self.cwd = rec["cwd"]
        if rec.get("gitBranch") and rec.get("gitBranch") != "HEAD":
            if rec["gitBranch"] != self.branch:
                self._add_keys(rec["gitBranch"], rx)
            self.branch = rec["gitBranch"]
        if t == "custom-title":
            self.title = rec.get("customTitle")
            self._add_keys(self.title, rx)
        elif t == "ai-title":
            self.ai_title = rec.get("aiTitle")
        elif t == "agent-color":
            self.color = rec.get("agentColor")
        elif t == "pr-link" and rec.get("prUrl"):
            if rec["prUrl"] not in self.pr_links:
                self.pr_links.append(rec["prUrl"])
            if rec["prUrl"] in self.prs:
                self.prs.remove(rec["prUrl"])
            self.prs.insert(0, rec["prUrl"])
            del self.prs[8:]
        elif t == "attachment" and not rec.get("isSidechain"):
            a = rec.get("attachment") or {}
            if a.get("hookEvent") == "SessionStart" and a.get("type") in ("hook_additional_context", "hook_success"):
                c = a.get("content")
                marks.instructed(self.marks, "\n".join(x for x in c if isinstance(x, str)) if isinstance(c, list) else c)
            elif a.get("hookEvent") == "Stop" and a.get("type") == "hook_blocking_error":
                marks.stop_hook(self.marks, (a.get("blockingError") or {}).get("blockingError"))
            elif a.get("hookEvent") == "StopFailure":  # the turn failed: it has no answer (TURN-14)
                marks.drop(self.marks)
        elif t == "system" and rec.get("subtype") == "away_summary":
            self.away, self.away_ts = rec.get("content"), ts
            self._add_keys(self.away, rx)
        elif t == "user" and not rec.get("isSidechain"):
            c = rec.get("message", {}).get("content")
            if isinstance(c, str):
                self._task_ended(c)  # M-0b: a notification that came as the next turn's prompt
            if isinstance(c, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
                self.pending_tool = self.pending_input = None
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in self._bg_calls:
                        self._waits_from(b, rec, ts)
                for b in c:  # an issue a call created: its key is in the result
                    if isinstance(b, dict) and b.get("tool_use_id") in self._creating:
                        self._creating.discard(b["tool_use_id"])
                        out = _text_of(b.get("content")) if not isinstance(b.get("content"), str) else b["content"]
                        # the key field of the answer, or an output that is little more than the key (a script printed it);
                        # not a key in an error message that came back with no error status
                        out = (out or "").strip()
                        m = re.search(r'"key"\s*:\s*"([A-Z][A-Z0-9]+-\d+)"', out) or (len(out) <= 40 and _KEY.search(out))
                        if m and not b.get("is_error"):
                            self._wrote(m[1] if m.lastindex else m[0], rx)
            elif not self.first_cmd and not self.first_prompt and "<command-name>" in _text_of(c):
                m = re.search(r"<command-name>(/[^<\s]+)</command-name>", _text_of(c))
                self.first_cmd = m.group(1) if m else None
            elif _is_human(rec):
                txt = _text_of(c).strip()
                self.first_prompt = self.first_prompt or txt[:500]
                self.record_prompt(txt, rec.get("timestamp"), limit=500)
                self.wake = None  # M-0b: the session is at work again; a new wake-up is scheduled anew
                self._turn("you", txt, rec.get("timestamp"))
                marks.drop(self.marks)
                self.pending_tool = self.pending_input = None
                self._add_keys(txt, rx)
                if len(self.search) < SEARCH_CAP:
                    self.search += "\n" + txt[:4000]
        elif t == "assistant" and not rec.get("isSidechain"):
            msg = rec.get("message") or {}
            if msg.get("model") and not msg["model"].startswith("<"):
                self.model = msg["model"]
            if rec.get("effort"):
                self.effort = rec["effort"]
            u = msg.get("usage") or {}
            if u.get("input_tokens") is not None:
                self.ctx = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
            c = msg.get("content")
            if isinstance(c, list):
                for b in c:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        self.visible_reply = False
                        marks.drop(self.marks)
                        self.pending_tool, self.pending_input = b.get("name"), tool_brief(b.get("input"))
                        inp = b.get("input") if isinstance(b.get("input"), dict) else {}
                        if inp.get("run_in_background") is True and b.get("id"):  # M-0b: what it says it waits for
                            self._bg_calls[b["id"]] = str(inp.get("description") or tool_brief(inp) or "").strip()[:140]
                        elif b.get("name") == "ScheduleWakeup":
                            sec, at = inp.get("delaySeconds"), _epoch(ts)
                            self.wake = None if inp.get("stop") or not isinstance(sec, (int, float)) or at is None else \
                                {"what": str(inp.get("reason") or "").strip()[:140], "until": at + min(max(sec, 60), 3600)}
                        ks, creates = issue_writes(b.get("name"), b.get("input"))
                        for k in ks:
                            self._wrote(k, rx)
                        if creates and b.get("id"):
                            self._creating.add(b["id"])
                    elif b.get("type") == "text" and b.get("text", "").strip():
                        if msg.get("model") == "<synthetic>" or rec.get("isApiErrorMessage"):
                            marks.drop(self.marks)  # an API error, not the model's answer: the turn failed (TURN-14)
                        else:
                            marks.answer(self.marks, b["text"], ts, msg.get("id") or rec.get("uuid"))  # the text as written
                        if not marks.repairing(self.marks):  # TURN-15: a repair is not the session's last words
                            self.visible_reply = True
                            self.last_text, self.last_text_ts = clip_text(b["text"]), ts
                        self._turn("claude", b["text"], ts)
                        self.pending_tool = self.pending_input = None
                        self._add_keys(b["text"], rx)
                    elif b.get("type") == "thinking" and rec.get("thinkingDisplay") == "updates" and (b.get("thinking") or "").strip():
                        # CARD-4: an update Claude Code shows the user in the terminal (a line with "· summary") is
                        # Claude's words of the turn as much as a text is; a hidden thought is written empty
                        self.visible_reply = False
                        self.last_text, self.last_text_ts = clip_text(b["thinking"]), ts
                        self._turn("claude", b["thinking"], ts)
                        self.pending_tool = self.pending_input = None


# AG-1 (#333): the other agents' closed sessions: each a function (key regex) -> {id: Entry with its agent}, which
# an agent's provider registers; the index holds them beside Claude's transcripts, so the archive, a task's earlier
# sessions and opening one again see every agent's.
CLOSED_SOURCES: list = []
CLAUDE_ON: list = [lambda: True]  # #444: whether Claude is on; the agents' layer sets it (core does not import it)


class Index:
    """Incremental index of every transcript in ~/.claude/projects, cached in ~/.mycenter/index.json."""

    def __init__(self):
        self.path = os.path.join(DATA, "index.json")
        self.lock = threading.Lock()
        # SPD-7 (#451): one reader of the transcripts at a time. The watcher, the page's requests and the board's other
        # threads read the live sessions; two readers of one transcript fed its entry twice and each moved its offset,
        # so the records after them (a session's answer) were never read
        self.reading = threading.RLock()
        self.entries = {}
        try:
            with cfgmod.read_open(self.path) as f:
                data = json.load(f)
            self.version = data.get("version") if isinstance(data, dict) else None
            if isinstance(data, dict) and data.get("version") == index_version():
                for d in data["entries"]:
                    self.entries[d["id"]] = Entry(**d)
        except Exception:
            pass

    def save(self):
        with self.lock:
            data = {"version": index_version(), "entries": [e.to_index() for e in self.entries.values()]}
        tmp = self.path + ".tmp"
        with cfgmod.private_open(tmp) as f:
            json.dump(data, f)
        os.replace(tmp, self.path)

    def update_file(self, path, rx=None):
        with self.reading:
            return self._update_file(path, rx)

    def _update_file(self, path, rx=None):
        try:
            st = os.stat(path)
        except FileNotFoundError:
            return None
        sid = os.path.basename(path)[:-6]
        e = self.entries.get(sid)
        if e and e.size == st.st_size and e.mtime == st.st_mtime and e.path == path:
            return e
        if not e or e.path != path or st.st_size < (e.offset or 0):
            e = Entry(id=sid, path=path)
        rx = rx or key_re()
        with open(path, "rb") as f:
            f.seek(e.offset)
            data = f.read()
        end = data.rfind(b"\n")
        if end >= 0:
            for line in data[: end + 1].splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if isinstance(rec, dict):
                    e.feed(rec, rx)
            e.offset += end + 1
        e.size, e.mtime = st.st_size, st.st_mtime
        with self.lock:
            self.entries[sid] = e
        return e

    def find_path(self, sid):
        e = self.entries.get(sid)
        if e and os.path.exists(e.path):
            return e.path
        hits = glob.glob(os.path.join(CLAUDE, "projects", "*", sid + ".jsonl"))
        return hits[0] if hits else None

    def scan_all(self):
        v = index_version()
        if v != getattr(self, "version", None):  # rules changed (settings): read every transcript again
            with self.lock:
                if getattr(self, "version", None) is not None:
                    self.entries = {}
                self.version = v
        rx = key_re()
        found = glob.glob(os.path.join(CLAUDE, "projects", "*", "*.jsonl")) if CLAUDE_ON[0]() else []  # #444: off, not read
        self.progress = [0, len(found)]  # read so far, of all: the page shows it while the board starts
        for p in found:
            self.update_file(p, rx)
            self.progress[0] += 1
        # a transcript that is gone (deleted in the Claude app, claude purge, cleanupPeriodDays) leaves the archive
        ids = {os.path.basename(p)[:-6] for p in found}
        others: dict = {}
        for source in CLOSED_SOURCES:  # AG-1 (#333): another agent's closed sessions, which its provider reads
            try:
                others.update(source(rx))
            except Exception:
                traceback.print_exc()
        with self.lock:
            self.entries.update(others)
            for sid in [k for k in self.entries if k not in ids and k not in others]:
                del self.entries[sid]
        self.save()


def _alive_nt(pid):
    """Windows: os.kill(pid, 0) there is Ctrl+C to the process, not a question; ask the system for the process."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5  # type: ignore[attr-defined]  # 5: access denied, so it exists
    try:
        code = ctypes.c_ulong()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def alive(pid):
    """Is the process running? (no ps: works without a terminal and on any OS)"""
    if os.name == "nt":
        try:
            return _alive_nt(pid)
        except (OSError, ValueError, TypeError, AttributeError):
            return False
    try:
        os.kill(int(pid), 0)
    except PermissionError:
        return True
    except (OSError, ValueError, TypeError):
        return False
    return True


PROC_TTL = 2.0
_procs_kept: dict = {"at": 0.0, "rows": {}}
_procs_lock = threading.Lock()


def _procs(pids):
    """#241: {pid: (its terminal tab's tty or None, its parent's pid or None)} for all of them in one ps. Kept PROC_TTL
    seconds: the walks of one refresh (the board, the Radar's parts, the colors) share it; a pid it lacks asks again."""
    want = sorted({int(p) for p in pids if str(p).isdigit()})
    now = time.monotonic()
    with _procs_lock:
        kept = _procs_kept["rows"]
        if now - _procs_kept["at"] < PROC_TTL and all(p in kept for p in want):
            return {p: kept[p] for p in want}
    rows = {p: (None, None) for p in want}  # a pid ps does not list (gone) is kept as such too
    if want:
        try:
            out = subprocess.run(["ps", "-o", "pid=,tty=,ppid=", "-p", ",".join(map(str, want))],
                                 capture_output=True, text=True, timeout=3).stdout
        except Exception:
            out = ""
        for line in out.splitlines():
            f = line.split()
            if len(f) >= 3 and f[0].isdigit():
                tty = f[1]  # no terminal: "??" on macOS, "?" on Linux
                rows[int(f[0])] = (None if tty.strip("?") == "" else "/dev/" + tty), (int(f[2]) if f[2].isdigit() else None)
    with _procs_lock:
        _procs_kept.update(at=now, rows=rows)
    return rows


def _proc(pid):
    """(its terminal tab's tty or None, its parent's pid or None): from the kept ps of all the sessions (#241)."""
    try:
        return _procs([pid]).get(int(pid), (None, None))
    except (TypeError, ValueError):
        return None, None


def _etime(t):
    """ps etime '[[dd-]hh:]mm:ss' -> seconds"""
    d, _, rest = t.strip().rpartition("-")
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(d) if d else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def background(pid):
    """Background shells Claude started (Bash run_in_background, monitors): direct child processes."""
    try:
        kids = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, timeout=3).stdout.split()
        if not kids:
            return []
        out = subprocess.run(["ps", "-o", "pid=,etime=,command=", "-p", ",".join(kids)],
                             capture_output=True, text=True, timeout=3).stdout
    except Exception:
        return []
    res = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        cmd = parts[2]
        m = re.search(r"\beval (.*)", cmd)  # Claude wraps commands: zsh -c 'source snapshot ... && eval <cmd>'
        cmd = (m.group(1) if m else cmd).strip("'\" ")
        res.append({"pid": int(parts[0]), "age": _etime(parts[1]), "cmd": cmd[:300]})
    return sorted(res, key=lambda r: -r["age"])


def live_sessions(index):
    """Registry files of running interactive sessions, merged with the transcript index."""
    out, regs = [], []
    for f in glob.glob(os.path.join(CLAUDE, "sessions", "*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        if d.get("kind") != "interactive":
            continue
        if not alive(d.get("pid")):  # process gone, stale registry file
            continue
        regs.append(d)
    _procs([d.get("pid") for d in regs])  # #241: one ps for all of them, not one each
    for d in regs:
        tty, ppid = _proc(d.get("pid"))  # tty: None for a session in the Claude app or an IDE: no terminal tab
        if ppid == os.getpid():  # S-14: the board's own headless claude (a recap, a check), not a session of the user's
            continue
        host = "app" if d.get("entrypoint") == "claude-desktop" else "term" if tty else "other"
        path = index.find_path(d.get("sessionId", ""))
        e = index.update_file(path) if path else None
        name = d.get("name")
        if d.get("nameSource") == "derived" and e:  # Claude Code made it from the directory: say what the session does
            name = e.ai_title or e.first_cmd or name
        out.append({"pid": d.get("pid"), "tty": tty, "bg": background(d.get("pid")) if d.get("status") == "shell" else [], "name": name, "name_source": d.get("nameSource"),
                    "status": d.get("status"), "status_since": int(d.get("statusUpdatedAt") or 0) / 1000,
                    "came": int(d.get("startedAt") or 0) / 1000,  # when the session came on the board (CARD-18)
                    "registry_cwd": d.get("cwd"), "entry": e.to_dict() if e else {"id": d.get("sessionId")},
                    "host": host, "app_id": d.get("hostSessionId") if host == "app" else None, "waiting_for": d.get("waitingFor")})
        if host == "app":
            appstore.mark(d.get("sessionId"))  # S-20: it ran a turn in the app: the board keeps it after the turn too
    seen = {s["entry"].get("id") for s in out}
    for sid, r, since in appstore.live():  # S-20: open in the app with no turn running: no process, no registry file
        if sid in seen:
            continue
        path = index.find_path(sid)
        e = index.update_file(path) if path else None
        out.append({"pid": None, "tty": None, "bg": [], "name": r["title"] or (e and (e.ai_title or e.first_cmd)) or None, "name_source": "app",
                    "status": "idle", "status_since": max(r["activity"], r["focused"]), "came": since, "registry_cwd": r["cwd"],
                    "entry": e.to_dict() if e else {"id": sid}, "host": "app", "app_id": r["app_id"], "waiting_for": None})
    return out


def asks(text):
    """TURN-6 (#457): the end of a message asks something: a question mark ends a sentence in its last paragraph
    (followed by a space or the end, not in a URL or a word): the plain, the full-width, the Arabic and the Greek one
    (U+037E, or ";" at the end after Greek text). Exact output (TURN-16) asks nothing. One rule for every reader."""
    if not text or not text.strip() or marks.is_exact(text):
        return False
    paras = [p for p in re.split(r"\n\s*\n", text.replace("\r", "")) if p.strip()]
    last = re.sub(r"[\s*_`)\]\"'»]+$", "", paras[-1])
    if re.search(r"[?\uff1f\u061f\u037e](?=\s|$)", re.sub(r"https?://\S+", " ", last)):
        return True
    return last.endswith(";") and bool(re.search(r"[\u0370-\u03ff\u1f00-\u1fff]", last[-80:]))


BG_KEEP = 10  # M-0b: the background tasks a session's entry keeps
BG_OLD = 3 * 3600  # M-0b: a background task older than this is a forgotten one (the card's alert says so), not a wait


def _epoch(ts):
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def waits_on(s, now=None):
    """M-0b (#581): what an idle live session waits for on its own, or None: a background task it started that has not
    ended (while Claude Code says its shells run: status "shell"; under BG_OLD), else a wake-up it scheduled that has
    not come. The words are its own: the task's description, the wake-up's reason (a shell's command when the
    transcript names none)."""
    e, now = s.get("entry") or {}, now or time.time()
    if s.get("status") == "shell":
        for w in e.get("bg_waits") or []:
            at = _epoch(w.get("ts"))
            if at is not None and now - at < BG_OLD:
                return w.get("what") or ""
        young = [b for b in s.get("bg") or [] if b.get("age", 0) < BG_OLD]
        if young:
            return (young[-1].get("cmd") or "")[:140]
    wk = e.get("wake")
    if wk and (wk.get("until") or 0) > now:
        return wk.get("what") or ""
    return None


def turn_mark(st):
    """TURN-18 (#395 step 4): the current turn's mark as the board decides by it, {mark, words, since}; None with no
    candidate or no mark (an uninstructed session, an unmarked answer: TURN-6 reads the text)."""
    r = marks.result(st) if st else None
    return {"mark": r["mark"], "words": r["words"], "since": r["since"]} if r and r["mark"] else None


def unanswered(st):
    """TURN-14 (#459): the instruction reached the session and its current turn has no answer of its own (a tool call
    or an interruption came after it): no question of this turn, the text before is not read."""
    return bool(st and st.get("on") and not st.get("blind") and marks.result(st) is None)


def classify(s):
    """State for the board: (lane, label), label = {code, arg?}; the page words it."""
    e, st = s["entry"], s.get("status")
    if s.get("orphan"):  # CX-24: its terminal closed while it asked; only Resume can answer it
        return "me", {"code": "noterm"}
    if st == "busy":
        return "busy", {"code": "working", "arg": e.get("pending_tool")}
    if st == "waiting":  # the registry knows what the session waits for, in a terminal and in the Claude app alike
        wf = s.get("waiting_for") or ""
        if wf.startswith("permission"):
            return "me", {"code": "permission", "arg": e.get("pending_tool")}
        if wf == "input needed":
            return "me", {"code": "question"}
    if st not in (None, "idle", "shell"):
        return "me", {"code": "status", "arg": st}  # unknown registry status (e.g. a prompt on screen): surface it
    if e.get("pending_tool"):
        return "me", {"code": "permission", "arg": e["pending_tool"]}
    tm = e.get("turn_mark")  # TURN-18: the session's own mark decides; 👉 is my turn, 💡 ✅ ⏳ 👥 are not
    if tm and tm.get("mark"):  # #656: the mark comes before a background task: the task is how it waits, the mark what for
        if tm["mark"] == "👉":
            return "me", {"code": "question", "arg": tm.get("words")}
        if tm["mark"] == "👥":  # M-0c (#601): it waits for another person, in its words
            return "others", {"code": "waits_for", "arg": tm.get("words")}
        return ("wait", {"code": "waits_on", "arg": tm.get("words")}) if tm["mark"] == "⏳" else ("done", {"code": "ready"})
    w = waits_on(s)  # M-0b (#581): idle with no mark, but its own work goes on: what it waits for, in its words
    if w is not None:
        return "wait", {"code": "waits_on", "arg": w}
    if e.get("unanswered"):  # TURN-14 (#459): an instructed turn with no answer asks nothing
        return "done", {"code": "ready"}
    if asks(e.get("last_text")):  # TURN-6: no mark, the end of the answer
        return "me", {"code": "question"}
    return "done", {"code": "ready"}
