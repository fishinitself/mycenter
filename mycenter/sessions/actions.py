"""Side effects: terminal tabs (focus, new tab, /exit; terminals.py), the Claude app, Jira lookups, launching claude."""
import contextlib, json, os, re, shlex, subprocess, sys, threading, time, urllib.parse, urllib.request, uuid

from ..settings import config as cfgmod
from ..settings import i18n
from . import appstore, assignments, starting, ops, terminals
from ..services import connections
from ..settings.i18n import UserError
from .core import DATA, config
from ..services import issuekeys

STATE_PATH = os.path.join(DATA, "state.json")


def load_state():
    try:
        with open(STATE_PATH) as f:
            return assignments.normalize(json.load(f))  # ASG-16: queue entries from before it, read as entries
    except Exception:
        return {"notes": {}, "tasks": {}, "dir_by_prefix": {}}


def save_state(st):
    """Only inside the state's lock (update_state, flush_links: ASG-18), so its .tmp is no one else's."""
    tmp = STATE_PATH + ".tmp"
    with cfgmod.private_open(tmp) as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_PATH)


_state_lock = threading.RLock()
_held = {"n": 0, "f": None}  # ASG-18: how deep this process is in the state's lock, and the open lock file


@contextlib.contextmanager
def _locked():
    """ASG-18 (#727): a read-modify-write of state.json is one at a time across processes too (a second board, the
    MCP server, a hook): a lock on state.json.lock from the read to the replace, taken once however deep the calls."""
    with _state_lock:
        if _held["n"] == 0:
            os.makedirs(DATA, exist_ok=True)
            f = cfgmod.private_open(STATE_PATH + ".lock", "a")
            try:
                if os.name == "nt":
                    import msvcrt
                    f.seek(0)
                    while True:
                        try:
                            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)  # type: ignore[attr-defined]
                            break
                        except OSError:  # LK_LOCK gives up after ten tries a second apart: wait on
                            pass
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX)  # type: ignore[attr-defined]
            except BaseException:
                f.close()
                raise
            _held["f"] = f
        _held["n"] += 1
        try:
            yield
        finally:
            _held["n"] -= 1
            if _held["n"] == 0:
                f, _held["f"] = _held["f"], None
                try:
                    if os.name == "nt":
                        import msvcrt
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
                finally:
                    f.close()  # closing it lets an flock go


def task_links(st):
    links = {}
    for key, sids in st.get("tasks", {}).items():
        for sid in sids:
            links.setdefault(sid, []).append(key)
    return links


def flush_links(store):
    """Commit pending task changes before acknowledging them. A retry writes the same keys."""
    with _locked():
        st = load_state()
        pending = st.pop("activity_links", [])
        if store is not None:  # None: no journal (ACT-13), the changes are dropped
            store.sync_links(pending, task_links(st), time.time())
        if pending:
            save_state(st)


def update_state(fn):
    """Read-modify-write of state.json under a lock (ASG-18: across processes too); fn(state) mutates it and may return
    a value; an exception in it writes nothing."""
    with _locked():
        st = load_state()
        before = task_links(st)
        r = fn(st)
        after = task_links(st)
        if before != after:
            at = time.time()
            for sid in before.keys() | after.keys():
                if before.get(sid) != after.get(sid):
                    st.setdefault("activity_links", []).append([sid, at, after.get(sid, [])])
        save_state(st)
        return r


PREFIX_KEEP = 5  # how many recent directories per issue key prefix are kept


def prefix_dir(prefix, st=None):
    """The directory for new sessions about issues with this key prefix: the config's dir_by_prefix (an explicit
    choice) or, else, the one remembered from earlier sessions, but only while all recent choices agree."""
    explicit = config()["dir_by_prefix"].get(prefix)
    if explicit:
        return os.path.expanduser(explicit)
    st = st if st is not None else load_state()
    recent = st.get("dirs_by_prefix", {}).get(prefix)
    if recent is None:  # older state: one remembered directory
        old = st.get("dir_by_prefix", {}).get(prefix)
        recent = [old] if old else []
    return recent[0] if recent and len(set(recent)) == 1 else None


def remember_prefix_dir(st, prefix, d):
    """Record the directory chosen for a session about an issue with this prefix (inside update_state)."""
    lst = st.setdefault("dirs_by_prefix", {}).get(prefix)
    if lst is None:
        old = st.get("dir_by_prefix", {}).get(prefix)
        lst = [old] if old else []
    st["dirs_by_prefix"][prefix] = ([d] + lst)[:PREFIX_KEEP]
    st.get("dir_by_prefix", {}).pop(prefix, None)


# ---- slash commands typed into a session: now if idle, else queued until it is ----

@contextlib.contextmanager
def holding(kind, key):
    """ASG-17: while the work inside runs, its lease (a claim's, a typing's) is renewed every TTL / 3, so it outlives
    any slow step; once the work ends, or the board stops, renewing stops and the lease runs out."""
    stop = threading.Event()

    def beat():
        while not stop.wait(assignments.TTL / 3):
            try:
                update_state(lambda st: assignments.renew(st, kind, key))
            except Exception:  # a failed write is tried again at the next beat
                pass
    t = threading.Thread(target=beat, daemon=True, name="lease")
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join()


def enqueue(st, sid, cmds, asg=None):
    """Queue commands for the session (inside update_state); same-kind commands (/model, /color, ...) replace older
    ones. asg: the assignment these texts are (ASG-16): its entry is queued once; whether a hand-over is the same task
    as one queued is the assignment's decision (assignments.make), never the queue's."""
    q = st.setdefault("pending", {}).setdefault(sid, [])
    for c in cmds:
        head = c.split()[0]
        if head.startswith("/") and head != "/compact":  # a newer /model, /color, ... replaces the older one
            q[:] = [x for x in q if x["text"].split()[0] != head]
        elif any(x.get("asg") == asg and (asg or x["text"] == c) for x in q):  # that task's entry, or a text with none
            continue
        q.append(assignments.entry(c, asg))


def queue_commands(sid, cmds):
    """Queue commands for the session."""
    update_state(lambda st: enqueue(st, sid, cmds))


STRAND_AFTER = 15  # seconds a session is gone before its queued tasks are taken off its queue (a resume is not a gap)
_gone: dict = {}  # sid -> when it was first seen gone with tasks queued


def strand_gone(live, now=None):
    """S-15: a session that went away with tasks still queued for its tab: the tasks (not the slash commands, which
    are safe to apply when it comes back) move to its "stranded" list, shown on its card; they are never typed into it
    on their own when it is resumed, maybe for other work. live: {sid: session}. Returns {sid: [texts moved]}."""
    now = now or time.time()
    queued = load_state().get("pending", {})
    for sid in list(_gone):
        if sid in live or sid not in queued:
            _gone.pop(sid, None)
    moved = {}
    for sid, q in queued.items():
        ids = [x["id"] for x in q if not assignments.is_cmd(x["text"])]
        if sid in live or not ids:
            continue
        if now - _gone.setdefault(sid, now) >= STRAND_AFTER:
            moved[sid] = ids
    out = {}
    if moved:
        def f(st):
            for sid, ids in moved.items():
                q = st.get("pending", {}).get(sid, [])
                gone = [x for x in q if x["id"] in ids]  # ASG-13: still queued now (one claimed meanwhile is not)
                q[:] = [x for x in q if x["id"] not in ids]
                if not q:
                    st.get("pending", {}).pop(sid, None)
                if not gone:
                    continue
                lst = st.setdefault("stranded", {}).setdefault(sid, [])
                for x in gone:  # ASG-10, ASG-16: the card's entry carries the assignment that failed, from its queue entry
                    if not any(y["text"] == x["text"] and y.get("asg") == x.get("asg") for y in lst):
                        lst.append({"id": x["id"], "text": x["text"], "at": now, **({"asg": x["asg"]} if x.get("asg") else {})})
                assignments.settle(st, sid, gone, "stranded")  # ASG-4
                out[sid] = [x["text"] for x in gone]
        update_state(f)
        for sid in moved:
            _gone.pop(sid, None)
    return out


def stranded(sid=None):
    """S-15: the tasks that did not reach their session before it went away: {sid: [{text, at}]}, or one session's."""
    s = load_state().get("stranded", {})
    return s.get(sid, []) if sid else s


def unstrand(sid, iid):
    """Take one stranded task off its session's list (sent now, or dropped): by its id (ASG-16), never every one of the
    same text."""
    def f(st):
        lst = [x for x in st.get("stranded", {}).get(sid, []) if x["id"] != iid]
        if lst:
            st["stranded"][sid] = lst
        else:
            st.get("stranded", {}).pop(sid, None)
    update_state(f)


def pending(sid=None):
    """The texts queued for each session (or one session's), in order (ASG-16: the entries' texts)."""
    p = {k: [x["text"] for x in q] for k, q in load_state().get("pending", {}).items()}
    return p.get(sid, []) if sid else p


# /model and /effort also save themselves as Claude Code's defaults for new sessions; the board changes
# only the one session, so it puts these settings back afterwards.
CLAUDE_SETTINGS = os.path.join(cfgmod.CLAUDE_HOME, "settings.json")
DEFAULT_KEYS = ("model", "modelSettings", "effortLevel")
_MISSING = object()


def _settings_snapshot():
    try:
        with open(CLAUDE_SETTINGS) as f:
            d = json.load(f)
    except Exception:
        return None
    return {k: d.get(k, _MISSING) for k in DEFAULT_KEYS}


def _settings_restore(snap):
    if snap is None:
        return
    try:
        with open(CLAUDE_SETTINGS) as f:
            d = json.load(f)
    except Exception:
        return
    if all(d.get(k, _MISSING) == v for k, v in snap.items()):
        return
    for k, v in snap.items():
        if v is _MISSING:
            d.pop(k, None)
        else:
            d[k] = v
    tmp = CLAUDE_SETTINGS + ".mycenter.tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, CLAUDE_SETTINGS)


RENAME_WAIT, RENAME_TRIES = 20, 2  # seconds to see a typed /rename take effect; times it is typed
_sent: dict = {}  # (sid, command) -> (when typed, times typed): a /rename stays queued until the session carries the name
_typed: dict = {}  # ASG-15: sid -> when a task was last typed into it
TYPED_WAIT = 10    # ASG-15: a session typed into this recently is not free yet: its turn may not show in the log so soon


def just_typed(sid, now=None):
    """ASG-15: a task was typed into the session a moment ago: whatever its status says, it is about to work."""
    return (now or time.time()) - _typed.get(sid, 0) < TYPED_WAIT


def _renamed(s, c):
    """A /rename took effect: the session (Claude Code's registry) carries the name. iTerm2 accepting the text does not
    mean Claude got it (a wrong tab, text in the input box): the command stays queued until then."""
    return c.startswith("/rename ") and (s.get("name") or "").strip() == c[len("/rename "):].strip()


def run_pending(live):
    """Type queued commands into idle live sessions. live: {sid: session}. Returns the sids served.
    A /rename is dropped from the queue only when the session carries the name; unseen after RENAME_WAIT s it is typed
    again, and after RENAME_TRIES times it is given up (the log says so)."""
    served = []
    for sid, cmds in list(pending().items()):
        s = live.get(sid)
        if not s or not s.get("tty") or not cmds:
            continue
        done = [c for c in cmds if _renamed(s, c)]  # took effect (perhaps while the session worked): nothing to type
        now = time.time()
        for c in cmds:
            t, n = _sent.get((sid, c), (0, 0))
            if c in done or not t or now - t < RENAME_WAIT or n < RENAME_TRIES:
                continue
            done.append(c)
            print(time.strftime("%H:%M:%S"), f"queued command not taken by session {sid[:8]} after {n} tries: {c[:80]}", file=sys.stderr, flush=True)
        if s.get("status") not in ("idle", "shell"):
            cmds = []  # nothing is typed into a working session
        touches_defaults = any(c.split()[0] in ("/model", "/effort") for c in cmds if c not in done)
        snap = _settings_snapshot() if touches_defaults else None
        try:
            for c in cmds:
                if c in done:
                    continue
                if c.startswith("/rename "):
                    t, n = _sent.get((sid, c), (0, 0))
                    if t and now - t < RENAME_WAIT:
                        continue  # typed a moment ago: wait to see it take effect
                task = not c.startswith("/")
                # ASG-10, ASG-13: a task is taken off the queue before it is typed: one taken meanwhile (cleared, sent
                # elsewhere) is not typed here, and none can be taken while it is typed
                eid = task and update_state(lambda st: assignments.reserve(st, sid, c))
                if task and not eid:
                    continue
                ok = False
                try:
                    with holding("typing", (sid, eid)) if task else contextlib.nullcontext():
                        ok = type_line(s["tty"], c) == "ok"
                finally:  # ASG-14: however typing ended (an error too), the reservation is settled or given back
                    if task:  # ASG-17: a write that fails leaves the typing's lease, which runs out
                        _typed[sid] = time.time() if ok else _typed.get(sid, 0)
                        assignments.TYPED[eid] = ok  # ASG-15: kept for recover() if this write fails
                        update_state(lambda st: assignments.done_typing(st, sid, ok, eid=eid))
                        assignments.TYPED.pop(eid, None)  # ASG-18: forgotten only once written
                if not ok:
                    break
                if c.startswith("/rename "):
                    t, n = _sent.get((sid, c), (0, 0))
                    _sent[(sid, c)] = (time.time(), n + 1)
                elif not task:  # ASG-14: a task is settled by done_typing: the same text queued again is not this one
                    done.append(c)
                time.sleep(1.2)
        finally:
            if touches_defaults:
                for _ in range(3):  # Claude Code may write the file a moment later
                    time.sleep(1.5)
                    _settings_restore(snap)

        def drop_done(st):  # only the commands typed (a task is settled by its reservation): more may be queued meanwhile
            q = st.get("pending", {}).get(sid, [])
            q[:] = [x for x in q if x["text"] not in done or not assignments.is_cmd(x["text"])]
            if not q:
                st.get("pending", {}).pop(sid, None)
        if done:
            update_state(drop_done)
            for c in done:
                _sent.pop((sid, c), None)
        served.append(sid)
    return served


# ---- terminal tab color (iTerm2 escape sequence written to the session's tty; other terminals are left alone) ----

TAB_RGB = {"red": (214, 69, 47), "blue": (58, 111, 196), "green": (47, 157, 87), "yellow": (212, 165, 20),
           "purple": (138, 79, 208), "orange": (224, 123, 34), "pink": (224, 82, 156), "cyan": (31, 166, 184)}
_tab_colors = {}  # tty -> color last written


def set_tab_color(tty, color):
    """Color the session's terminal tab (an iTerm2 tab, a tmux window); color None resets it."""
    if not tty or not tty.startswith("/dev/") or not terminals.of_tty(tty).color:
        return False
    rgb = (config().get("tab_colors") or {}).get(color) or TAB_RGB.get(color)
    try:
        terminals.of_tty(tty).set_color(tty, rgb if color else None)
    except Exception:
        return False
    _tab_colors[tty] = color
    return True


def sync_tab_colors(live):
    """Keep each live session's tab in its Claude color; reset tabs whose session ended."""
    if config().get("tab_color") is False:
        return
    seen = set()
    for s in live.values():
        tty, color = s.get("tty"), (s.get("entry") or {}).get("color")
        if not tty:
            continue
        seen.add(tty)
        if color and _tab_colors.get(tty) != color:
            set_tab_color(tty, color)
    for tty in [t for t in _tab_colors if t not in seen]:
        if _tab_colors[tty]:
            set_tab_color(tty, None)
        _tab_colors.pop(tty, None)


def pick_color(used, prefer=None):
    """A color for a new session: the preferred one (e.g. the task's earlier color), else the least used."""
    colors = config()["colors"]
    if prefer in colors:
        return prefer
    auto = [c for c in colors if c not in (config().get("auto_colors_exclude") or [])] or colors
    return min(auto, key=lambda c: (used.count(c), auto.index(c))) if auto else None


# ---- the session's terminal tab: terminals.py has a driver per terminal app ----

def focus(tty):
    return terminals.of_tty(tty).focus(tty)


_typing: dict = {}  # tty -> its lock: S-10, one thing at a time is typed into a tab
_typing_guard = threading.Lock()


def _tab_lock(tty):
    with _typing_guard:
        return _typing.setdefault(tty, threading.Lock())


def type_line(tty, text):
    """S-10: empty the input box, then type the line and submit it; two calls for one tab do not interleave (else two
    lines typed at once would go out glued, as "/exit/exit")."""
    with _tab_lock(tty):
        clear_input(tty)
        return terminals.of_tty(tty).type_line(tty, text)


def clear_input(tty):
    """Empty Claude Code's input box before typing into it, so the text is not glued to what is there. What is
    there is mostly Claude's grey suggestion, which the screen's plain text cannot tell from typed text; text the
    user typed and did not send goes too (rules.md S-10). Backspaces with a margin: the screen's count is rough."""
    d = draft(tty)
    if d:
        terminals.of_tty(tty).erase(tty, len(d) + 10)
        time.sleep(0.3)


def screen(tty):
    return terminals.of_tty(tty).screen(tty)


watch_front, front, wait_front = terminals.watch_front, terminals.front, terminals.wait_front


_RULE = re.compile(r"^\s*─{10,}")  # the top rule may carry the session's name at its end
_PROMPT = re.compile(r"^\s*[❯>][ \xa0]?")


def draft(tty):
    """What waits unsent in Claude Code's input box: "" when it is empty, None when it cannot be told (no screen, no
    input box on it). The box is the prompt line between the last two horizontal rules; a hint ('Try "...') is empty."""
    try:
        lines = (screen(tty) or "").splitlines()
    except Exception:
        return None
    rules = [i for i, line in enumerate(lines) if _RULE.match(line)]
    for a, b in reversed(list(zip(rules, rules[1:]))):
        box = lines[a + 1:b]
        if box and _PROMPT.match(box[0]):
            text = " ".join([_PROMPT.sub("", box[0], count=1)] + box[1:]).replace("\xa0", " ").strip()
            return "" if text.startswith('Try "') else text
    return None


# Claude Code asks before exiting a session that still has background shells
BG_EXIT_PROMPT = ("Background work is running", "Exit and stop tasks")


SHELLS = {"login", "zsh", "-zsh", "bash", "-bash", "fish", "-fish", "sh", "-sh"}


def tab_is_bare_shell(tty):
    """True when only the login shell is left in the tab (nothing else would be killed by closing it)."""
    try:
        out = subprocess.run(["ps", "-o", "comm=", "-t", tty.replace("/dev/", "")],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return False
    names = [os.path.basename(l.strip()) if not l.strip().startswith("-") else l.strip() for l in out.splitlines() if l.strip()]
    return bool(names) and all(n in SHELLS for n in names)


def close_tab_after_exit(tty, pid, timeout=20):
    """Wait for the Claude process to end, then close its terminal tab if only a bare shell is left."""
    drv = terminals.of_tty(tty)  # while Claude still runs on the tty
    deadline = time.time() + timeout
    while time.time() < deadline:
        if subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode != 0:
            break
        time.sleep(0.5)
    else:
        return "claude-still-running"
    time.sleep(0.5)
    if not tab_is_bare_shell(tty):
        return "tab-busy"
    return drv.close(tty)


EXIT_ONCE = 30  # seconds: S-10, a second close of a session meanwhile types nothing
_exits: dict = {}  # tty -> when /exit was typed there


def send_exit(tty, stop_background=False):
    """Type /exit; if Claude asks what to do with background tasks, confirm the highlighted
    first option ("Exit and stop tasks"). Returns ok, ok-stopped-background or notfound. /exit goes once: a second
    close in the next EXIT_ONCE seconds (a double click, the power switch meanwhile) answers "ok" and types nothing,
    since a second /exit would go out glued to the first or, once Claude is gone, into the shell."""
    with _typing_guard:
        if time.time() - _exits.get(tty, 0) < EXIT_ONCE:
            return "ok"
        _exits[tty] = time.time()
    drv = terminals.of_tty(tty)
    r = type_line(tty, "/exit")
    if r != "ok":
        _exits.pop(tty, None)  # nothing was typed: a close may try again
    if r != "ok" or not stop_background:
        return r
    for _ in range(12):
        time.sleep(0.5)
        txt = drv.screen(tty)[-3000:]
        if all(m in txt for m in BG_EXIT_PROMPT):
            drv.enter(tty)  # Enter on the highlighted option
            return "ok-stopped-background"
    return r


def new_tab(command, where=None):
    """A new terminal tab running the command line, in the terminal `where` names (an agent's own choice, AG-6), else
    the one open_in names; iTerm2 when it names none."""
    return terminals.DRIVERS.get(where or config().get("open_in"), terminals.DEFAULT).new_tab(command)


def projects():
    """Candidate working directories: the roots and their subdirectories."""
    out = []
    for r in config()["roots"]:
        r = os.path.expanduser(r)
        if not os.path.isdir(r):
            continue
        out.append(r)
        out += sorted(os.path.join(r, d) for d in os.listdir(r)
                      if not d.startswith(".") and os.path.isdir(os.path.join(r, d)))
    return out


# ---- the Claude app: sessions open through its claude:// links (undocumented; seen in Claude 5.11) ----
APP_PROMPT_MAX = 2000  # a longer prompt goes to a file, the link carries a line that points to it


def in_app():
    return config().get("open_in") == "app"


def open_url(url):
    """Hand a URL to the OS: the app registered for its scheme opens it."""
    if sys.platform == "darwin":
        subprocess.run(["open", url], capture_output=True, timeout=15)
    elif os.name == "nt":
        getattr(os, "startfile")(url)  # the Windows shell opener (not in os elsewhere)
    else:
        subprocess.run(["xdg-open", url], capture_output=True, timeout=15)


def app_new(cwd, prompt=None):
    """A new session in the Claude app, in cwd, with the prompt in its input box (the user sends it)."""
    q = {"folder": cwd}
    if prompt:
        if len(prompt) > APP_PROMPT_MAX:
            pdir = os.path.join(DATA, "prompts")
            cfgmod.private_dir(pdir)
            pf = os.path.join(pdir, "app-" + uuid.uuid4().hex[:12] + ".md")
            with cfgmod.private_open(pf) as f:
                f.write(prompt)
            prompt = i18n.text("app_prompt_file", config().get("language") or "en", path=pf)
        q["q"] = prompt
    open_url("claude://code/new?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote))


def set_transcript_title(path, sid, title):
    """Append a custom-title record to a closed session's transcript, as /rename and the Claude app's own rename do:
    the app takes a session's title from it when it imports the session."""
    title = " ".join((title or "").split())[:200]
    if not title or not path or not os.path.isfile(path):
        return
    with open(path, "rb+") as f:
        f.seek(0, os.SEEK_END)
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")
        f.write((json.dumps({"type": "custom-title", "customTitle": title, "sessionId": sid}, ensure_ascii=False) + "\n").encode())


def app_resume(sid):
    """Open a Claude Code session in the Claude app (a session from a terminal is imported first)."""
    open_url("claude://resume?session=" + urllib.parse.quote(sid))


NAME_MAX = 80  # a session's name: the card shows what fits, the tab and /resume list the rest


def session_name(text, n=NAME_MAX):
    """A name for a new session: whole words up to n characters, "…" when cut."""
    text = " ".join((text or "").split())
    if len(text) <= n:
        return text
    cut = text[:n - 1]
    return (cut.rsplit(" ", 1)[0] if " " in cut[n // 2:] else cut).rstrip(" ,.;:-–") + "…"


# S-16: the starts of the last seconds: (folder, resumed id, fork, name, prompt) -> (when, the session id it gave)
_STARTS, _STARTS_LOCK, START_AGAIN = {}, threading.Lock(), 30


def launch(cwd, name=None, prompt=None, resume=None, fork=False, session_id=None, model=None, effort=None, color=None):
    """S-16: the same start asked again within START_AGAIN seconds (a second click, a lagging page, another tab) starts
    nothing: it gives the session the first one started."""
    if not resume:
        session_id = session_id or str(uuid.uuid4())
    key = (os.path.expanduser(cwd), resume or "", bool(fork), name or "", prompt or "")
    with _STARTS_LOCK:
        now = time.time()
        for k in [k for k, (at, _) in _STARTS.items() if now - at > START_AGAIN]:
            del _STARTS[k]
        if key in _STARTS:
            return _STARTS[key][1]
        _STARTS[key] = (now, session_id or resume)  # known before it starts: a second ask while it starts gets it too
    try:
        sid = _launch(cwd, name, prompt, resume, fork, session_id, model, effort, color)
    except BaseException:
        with _STARTS_LOCK:
            _STARTS.pop(key, None)  # it did not start: it may be asked again at once
        raise
    with _STARTS_LOCK:
        _STARTS[key] = (now, sid)
    return sid


def _launch(cwd, name, prompt, resume, fork, session_id, model, effort, color):
    """Start or resume a session in a terminal tab (iTerm2 or Terminal), or in the Claude app when open_in is "app": there the name,
    model, effort, permission mode and color cannot be set, a prompt waits in the input box (without one, "/rename <name>" does, which
    names the session), and the new session's id is unknown (None)."""
    cwd = os.path.expanduser(cwd)
    if not os.path.isdir(cwd):
        raise UserError("no_dir", path=cwd)
    ops.step("terminal")
    if in_app():
        if fork:
            raise UserError("fork_in_app")
        sent = time.time()
        if resume:
            appstore.mark(resume, sent)  # S-20: the board's session in the app from now (forgotten if the app never has it)
            app_resume(resume)
        else:
            # without any text the app stops after its workspace-trust question; /rename also names the session
            name = " ".join((name or "").split()) or os.path.basename(cwd.rstrip(os.sep)) or cwd
            app_new(cwd, prompt or "/rename " + name)
            threading.Thread(target=lambda: appstore.mark(appstore.wait_new(cwd, sent)), daemon=True).start()  # S-20
        return None
    cmd = ["claude"]
    if resume:
        cmd += ["--resume", resume] + (["--fork-session"] if fork else [])
    else:
        cmd += ["--session-id", session_id]
    if name:
        cmd += ["-n", name]
    ns = config().get("new_session") or {}
    model, effort = model or (None if resume else ns.get("model")), effort or (None if resume else ns.get("effort"))
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    if ns.get("permission_mode") and not resume:  # a resumed session keeps its own mode (S-1)
        cmd += ["--permission-mode", ns["permission_mode"]]
    line = "cd " + shlex.quote(cwd) + " && " + " ".join(shlex.quote(c) for c in cmd)
    if prompt:
        pdir = os.path.join(DATA, "prompts")
        cfgmod.private_dir(pdir)
        pf = os.path.join(pdir, (session_id or resume) + ".md")
        with cfgmod.private_open(pf) as f:
            f.write(prompt)
        line += ' "$(cat ' + shlex.quote(pf) + ')"'
    if (session_id or resume) and not fork and os.name != "nt":  # a POSIX shell only
        line = starting.prefix(session_id or resume) + line  # S-21: the board can read the tab while it starts
    new_tab(line)
    if color and session_id and not resume:
        queue_commands(session_id, ["/color " + color])  # no CLI flag for it: applied once the session is idle
    return session_id


# --- Jira / Service Desk ---------------------------------------------------



def jira_issue(key):
    key = key.strip().upper()
    if not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key):
        raise UserError("bad_key", key=key)
    inst = issuekeys.jira_for(key)
    if not inst:
        raise UserError("no_jira_for", key=key, path=cfgmod.PATH)
    d = connections.jira.get(inst, f"/rest/api/2/issue/{key}?fields=summary,status,issuetype,description,assignee,components")
    f = d["fields"]
    guess = prefix_dir(key.split("-")[0])
    return {"key": key, "url": issuekeys.issue_url(key), "summary": f.get("summary") or "",
            "status": (f.get("status") or {}).get("name"), "type": (f.get("issuetype") or {}).get("name"),
            "assignee": (f.get("assignee") or {}).get("displayName"),
            "components": [c.get("name") for c in f.get("components") or []],
            "description": (f.get("description") or "")[:4000],
            "dir": os.path.expanduser(guess) if guess else None}


def task_prompt(issue, notes, lang="en", lines=None):
    """Starter prompt for a session about an issue, in the page's language; config "task_prompt"
    (a list of lines) overrides the template."""
    lang = i18n.lang_of(lang)
    lines = lines or config().get("task_prompt") or i18n.TASK_PROMPT[lang]
    part = i18n.PROMPT_PARTS[lang]
    vals = {**{k: issue.get(k) or "" for k in ("key", "summary", "url", "type", "status", "description")},
            "components": ", ".join(issue.get("components") or []),
            "components_line": (part["components"] + ", ".join(issue["components"])) if issue.get("components") else "",
            "description_block": ("\n" + part["description"] + "\n" + issue["description"]) if issue.get("description") else "",
            "notes_block": ("\n" + part["notes"] + "\n" + "\n".join(f"- {n}" for n in notes)) if notes else "",
            "notes": "\n".join(f"- {n}" for n in notes)}
    out = [line.format(**vals) for line in lines]
    return "\n".join(l for l in out if l.strip()).strip()
