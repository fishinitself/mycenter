"""Terminal drivers: what the board does with a session's terminal tab (go to it, type into it, read it, close it,
open a new one), found by the session's tty. iTerm2 and Terminal.app on macOS, through AppleScript.

A session's terminal is found from its processes: the parent chain of the tty's processes leads to the terminal app.
No call starts a terminal app that is not running, except new_tab."""
import glob, json, os, select, shutil, subprocess, threading, time

from ..settings.config import private_open


def _as(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def osa(script):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or "osascript failed")
    return r.stdout.strip()


class Driver:
    key = ""         # the open_in value that opens new sessions here
    app = ""         # the app's process name (frontmost app, "is running")
    color = False    # can color a tab (set_tab_color)

    def focus(self, tty): ...
    def type_line(self, tty, text): ...  # type text and submit it: "ok" or "notfound"
    def enter(self, tty): ...            # press Enter
    def erase(self, tty, n): ...         # press Backspace n times (a driver without it leaves the input as it is)
    def screen(self, tty): ...           # the tab's visible text
    def close(self, tty): ...
    def new_tab(self, command): ...      # a new tab (or window) running a shell command line
    def set_color(self, tty, rgb): ...   # color the tab; rgb None resets it (only when color is True)


# MCP-4: going to an iTerm2 tab through one long-lived osascript (JavaScript) that reads a tty per line and answers
# "ok" or "notfound": about 35 ms a time, where a new osascript for each is 250-450 ms (most of it its start). It reads
# every tab's tty in one Apple Event, then selects the tab and brings iTerm2 forward.
_FOCUS_JXA = r'''ObjC.import("Foundation");
const it = Application("iTerm2");
const inp = $.NSFileHandle.fileHandleWithStandardInput, out = $.NSFileHandle.fileHandleWithStandardOutput;
const say = s => out.writeData($(s + "\n").dataUsingEncoding($.NSUTF8StringEncoding));
function focus(tty) {
  if (!it.running()) return "notfound";
  const L = it.windows.tabs.sessions.tty();
  for (let wi = 0; wi < L.length; wi++) for (let ti = 0; ti < L[wi].length; ti++) for (let si = 0; si < L[wi][ti].length; si++)
    if (L[wi][ti][si] === tty) { const w = it.windows[wi]; w.select(); w.tabs[ti].select(); w.tabs[ti].sessions[si].select(); it.activate(); return "ok"; }
  return "notfound";
}
let buf = "";
for (;;) {
  const d = inp.availableData;
  if (d.length == 0) break;
  buf += $.NSString.alloc.initWithDataEncoding(d, $.NSUTF8StringEncoding).js;
  let i;
  while ((i = buf.indexOf("\n")) >= 0) { const line = buf.slice(0, i); buf = buf.slice(i + 1); let r; try { r = focus(line); } catch (e) { r = "error"; } say(r); }
}'''


class FocusWorker:
    """The long-lived osascript for going to a tab; any trouble (it died, an error, no answer in 3 s) gives None, and
    the caller goes the slow way; the next call starts a new one."""
    def __init__(self, cmd):
        self.cmd, self.p, self.lock = cmd, None, threading.Lock()

    def _start(self):
        self.p = subprocess.Popen(self.cmd, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)

    def warm(self):
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                try:
                    self._start()
                except OSError:
                    self.p = None

    def ask(self, line, timeout=3.0):
        with self.lock:
            try:
                if self.p is None or self.p.poll() is not None:
                    self._start()
                assert self.p and self.p.stdin and self.p.stdout
                self.p.stdin.write(line + "\n")
                self.p.stdin.flush()
                if not select.select([self.p.stdout], [], [], timeout)[0]:
                    raise TimeoutError
                r = self.p.stdout.readline().strip()
                if r in ("ok", "notfound"):
                    return r
                raise RuntimeError(r)
            except Exception:
                if self.p:
                    self.p.kill()
                self.p = None
                return None


class ITerm(Driver):
    key, app, color = "iterm", "iTerm2", True
    worker = FocusWorker(["osascript", "-l", "JavaScript", "-e", _FOCUS_JXA])

    def _with(self, tty, body):
        return f'''if application "iTerm2" is not running then return "notfound"
tell application "iTerm2"
  repeat with w in windows
    repeat with t in tabs of w
      repeat with s in sessions of t
        if tty of s is {_as(tty)} then
          {body}
          return "ok"
        end if
      end repeat
    end repeat
  end repeat
  return "notfound"
end tell'''

    def focus(self, tty):
        return self.worker.ask(tty) or osa(self._with(tty, "select w\n          tell t to select\n          tell s to select\n          activate"))

    def type_line(self, tty, text):
        """Type the text, then press Enter separately: Claude Code takes fast input as a paste, and a newline inside
        a paste is part of the text, not a submit."""
        r = osa(self._with(tty, "tell s to write text " + _as(text) + " newline no"))
        if r != "ok":
            return r
        time.sleep(0.4 + min(len(text), 2000) / 4000)
        return self.enter(tty)

    def enter(self, tty):
        return osa(self._with(tty, 'tell s to write text ""'))

    def erase(self, tty, n):
        keys = "set b to \"\"\n          repeat %d times\n            set b to b & (character id 127)\n          end repeat" % int(n)
        return osa(self._with(tty, keys + "\n          tell s to write text b newline no"))

    def screen(self, tty):
        out = osa(self._with(tty, "return text of s").replace('return "ok"', ""))
        return "" if out == "notfound" else out

    def close(self, tty):
        return osa(self._with(tty, "tell s to close"))

    def set_color(self, tty, rgb):
        """iTerm2 reads this escape sequence written to the tab's tty; the program in the tab never sees it."""
        seq = ("\033]6;1;bg;*;default\a" if not rgb else
               "".join(f"\033]6;1;bg;{c};brightness;{v}\a" for c, v in zip(("red", "green", "blue"), rgb)))
        with open(tty, "w", encoding="utf-8") as f:
            f.write(seq)

    def new_tab(self, command):
        return osa(f'''tell application "iTerm2"
  activate
  if (count of windows) = 0 then
    set w to (create window with default profile)
  else
    set w to current window
    tell w to create tab with default profile
  end if
  tell current session of w to write text {_as(command)}
  return "ok"
end tell''')


class Terminal(Driver):
    """macOS Terminal.app. do script types a line and Enter in one go: Claude Code runs a short line at once, but takes
    a longer one (checked: 100 characters and more, not 60) or several lines as a paste, where the Enter stays in the
    text; then a separate Enter submits it. A short line gets no second Enter: after /exit it could answer Claude's
    question about background tasks. New sessions open in a new window (a tab with "Prefer tabs: Always" in macOS)."""
    key, app = "terminal", "Terminal"
    PASTE_FROM = 50  # a line this long, or with a newline, gets a separate Enter

    def _with(self, tty, body):
        return f'''if application "Terminal" is not running then return "notfound"
tell application "Terminal"
  repeat with w in windows
    repeat with t in tabs of w
      if tty of t is {_as(tty)} then
        {body}
        return "ok"
      end if
    end repeat
  end repeat
  return "notfound"
end tell'''

    def focus(self, tty):
        return osa(self._with(tty, "set selected of t to true\n        set index of w to 1\n        activate"))

    def type_line(self, tty, text):
        r = osa(self._with(tty, "do script " + _as(text) + " in t"))
        if r != "ok" or (len(text) < self.PASTE_FROM and "\n" not in text):
            return r
        time.sleep(0.4 + min(len(text), 2000) / 4000)
        return self.enter(tty)

    def enter(self, tty):
        return osa(self._with(tty, 'do script "" in t'))

    def screen(self, tty):
        out = osa(self._with(tty, "return history of t").replace('return "ok"', ""))
        return "" if out == "notfound" else out[-20000:]

    def close(self, tty):
        return osa(self._with(tty, "if (count of tabs of w) is 1 then\n          close w\n        else\n          close t\n        end if"))

    def new_tab(self, command):
        """A new window; when Terminal is not running yet, the window it opens on launch."""
        return osa(f'''set fresh to application "Terminal" is not running
tell application "Terminal"
  activate
  if fresh then
    repeat 20 times
      if (count of windows) > 0 then exit repeat
      delay 0.1
    end repeat
  end if
  if fresh and (count of windows) > 0 then
    do script {_as(command)} in window 1
  else
    do script {_as(command)}
  end if
  return "ok"
end tell''')


class Tmux(Driver):
    """tmux, on macOS and Linux: a session's tab is a tmux pane, found by its tty. Only the default tmux server
    (TMUX_TMPDIR moves its socket). "Go to" selects the pane's window and pane, then brings forward the terminal tab
    where a tmux client shows that session; with no client attached, the session has to be attached by hand
    (tmux attach), or a new session opens a terminal tab for it."""
    key, app, color = "tmux", "tmux", True
    SESSION = "mycenter"  # the tmux session new windows go to when no tmux server runs yet

    def _bin(self):
        return shutil.which("tmux") or next((p for p in ("/opt/homebrew/bin/tmux", "/usr/local/bin/tmux", "/usr/bin/tmux")
                                             if os.path.exists(p)), None)

    def run(self, *args):
        exe = self._bin()
        if not exe:
            raise RuntimeError("tmux is not installed")
        r = subprocess.run([exe, *args], capture_output=True, text=True, timeout=10)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "tmux failed")
        return r.stdout

    def panes(self):
        """{pane tty: (pane id, session name)} of the default server; {} when none runs."""
        try:
            out = self.run("list-panes", "-a", "-F", "#{pane_tty}\t#{pane_id}\t#{session_name}")
        except Exception:
            return {}
        return {t: (p, sname) for t, p, sname in (line.split("\t") for line in out.splitlines() if line.count("\t") == 2)}

    def pane(self, tty):
        return self.panes().get(tty, (None, None))[0]

    def clients(self):
        """[(client tty, session name)]: the terminals where tmux is attached."""
        try:
            out = self.run("list-clients", "-F", "#{client_tty}\t#{client_session}")
        except Exception:
            return []
        return [tuple(line.split("\t", 1)) for line in out.splitlines() if "\t" in line]

    def focus(self, tty):
        p, sname = self.panes().get(tty, (None, None))
        if not p:
            return "notfound"
        self.run("select-window", "-t", p)
        self.run("select-pane", "-t", p)
        clients = self.clients()
        shown = [c for c, cs in clients if cs == sname]
        if not shown and clients:  # no terminal shows that session: switch the first client to it
            self.run("switch-client", "-c", clients[0][0], "-t", sname)
            shown = [clients[0][0]]
        if shown:
            host = of_tty(shown[0])  # the terminal tab the tmux client runs in
            if host is not self:
                try:
                    host.focus(shown[0])
                except Exception:
                    pass
        return "ok"

    def active_pane(self, client_tty):
        """The tty of the pane a tmux client shows, or None when the tty is no tmux client."""
        if not any(c == client_tty for c, _ in self.clients()):
            return None
        try:
            return self.run("display-message", "-c", client_tty, "-p", "#{pane_tty}").strip() or None
        except Exception:
            return None

    def type_line(self, tty, text):
        """Type the text, then Enter separately: Claude Code takes fast input as a paste (see ITerm.type_line)."""
        p = self.pane(tty)
        if not p:
            return "notfound"
        self.run("send-keys", "-t", p, "-l", text)
        time.sleep(0.4 + min(len(text), 2000) / 4000)
        return self.enter(tty)

    def enter(self, tty):
        p = self.pane(tty)
        if not p:
            return "notfound"
        self.run("send-keys", "-t", p, "Enter")
        return "ok"

    def erase(self, tty, n):
        p = self.pane(tty)
        if not p:
            return "notfound"
        self.run("send-keys", "-t", p, *["BSpace"] * int(n))
        return "ok"

    def screen(self, tty):
        p = self.pane(tty)
        return self.run("capture-pane", "-p", "-J", "-t", p) if p else ""

    def close(self, tty):
        p = self.pane(tty)
        if not p:
            return "notfound"
        self.run("kill-pane", "-t", p)
        return "ok"

    def new_tab(self, command):
        """A new tmux window running the command line in its shell. With no tmux server, a new tmux session; when no
        terminal shows that session, a tab of the system's terminal attaches to it."""
        clients = self.clients()
        try:
            sessions = self.run("list-sessions", "-F", "#{session_name}").split()
        except Exception:
            sessions = []
        sname = clients[0][1] if clients else (self.SESSION if self.SESSION in sessions else (sessions or [None])[0])
        if sname:
            p = self.run("new-window", "-P", "-F", "#{pane_id}", "-t", sname + ":").strip()
        else:
            sname = self.SESSION
            p = self.run("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", sname, "-x", "200", "-y", "50").strip()
        self.run("send-keys", "-t", p, "-l", command)
        self.run("send-keys", "-t", p, "Enter")
        if not any(cs == sname for _, cs in self.clients()):
            host = DRIVERS["iterm"] if os.path.isdir("/Applications/iTerm.app") else DRIVERS["terminal"]
            try:
                host.new_tab("tmux attach -t " + sname)
            except Exception:
                pass  # no terminal app to script (Linux): attach by hand
        return "ok"

    def set_color(self, tty, rgb):
        """The window's name in the tmux status line takes the color."""
        p = self.pane(tty)
        if not p:
            return
        for opt in ("window-status-style", "window-status-current-style"):
            if rgb:
                self.run("set-window-option", "-t", p, opt, "bg=#%02x%02x%02x,fg=white" % tuple(rgb))
            else:
                self.run("set-window-option", "-u", "-t", p, opt)


class Demo(Driver):
    """DEMO-3: the demo's stand-in sessions' terminals (pseudo-terminals the demo holds, listed in $MYCENTER_DEMO_TTYS):
    a line the board types goes to the session's history as Claude Code writes it, and the session works on it; a
    /rename renames it. Nothing reaches a terminal: there is none to go to."""
    key = "demo"

    def ttys(self):
        p = os.environ.get("MYCENTER_DEMO_TTYS")
        try:
            with open(p, encoding="utf-8") as f:  # type: ignore[arg-type]
                return json.load(f)
        except (OSError, TypeError, ValueError):
            return {}

    def _session(self, sid):
        """The stand-in's registry file and its transcript, in the demo's Claude home."""
        from ..settings.config import CLAUDE_HOME
        reg = None  # the demo's own Claude home: its files are written private (SEC-7) like the board's
        for p in glob.glob(os.path.join(CLAUDE_HOME, "sessions", "*.json")):
            try:
                with open(p, encoding="utf-8") as f:
                    if json.load(f).get("sessionId") == sid:
                        reg = p
            except (OSError, ValueError):
                continue
        tr = next(iter(glob.glob(os.path.join(CLAUDE_HOME, "projects", "*", sid + ".jsonl"))), None)
        return reg, tr

    def focus(self, tty):
        return "ok"

    def type_line(self, tty, text):
        sid = self.ttys().get(tty)
        if not sid:
            return "notfound"
        reg, tr = self._session(sid)
        if not reg or not tr:
            return "notfound"
        now = time.time()
        with open(reg, encoding="utf-8") as f:
            d = json.load(f)
        if text.startswith("/rename "):
            d.update(name=text[8:].strip(), nameSource="user")
        elif not text.startswith("/"):  # a prompt: the session takes it and works (other commands change nothing here)
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + ".000Z"
            with private_open(tr, "a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "sessionId": sid, "cwd": d.get("cwd"), "timestamp": stamp,
                                    "message": {"role": "user", "content": text}}, ensure_ascii=False) + "\n")
            d.update(status="busy", statusUpdatedAt=int(now * 1000))
        d["updatedAt"] = int(now * 1000)
        with private_open(reg, "w", encoding="utf-8") as f:
            json.dump(d, f)
        return "ok"

    def enter(self, tty):
        return "ok"

    def erase(self, tty, n):
        return None

    def screen(self, tty):
        return ""

    def close(self, tty):
        return None

    def new_tab(self, command):
        return False


DRIVERS = {d.key: d for d in (ITerm(), Terminal(), Tmux())}
DEMO = Demo()
DEFAULT = DRIVERS["iterm"]

_of: dict = {}  # (tty, its first process) -> driver: a tty is reused by another terminal once its tab is closed


def of_tty(tty):
    """The driver of the terminal the tty belongs to: the parent chain of a process on the tty leads to the app."""
    if os.environ.get("MYCENTER_DEMO_TTYS") and tty in DEMO.ttys():
        return DEMO  # DEMO-3
    try:
        pids = subprocess.run(["ps", "-o", "pid=", "-t", tty.replace("/dev/", "")], capture_output=True, text=True,
                              timeout=5).stdout.split()
    except Exception:
        return DEFAULT
    pid = int(pids[0]) if pids else 0
    if (tty, pid) in _of:
        return _of[(tty, pid)]
    drv = DEFAULT
    try:
        p = pid
        for _ in range(12):
            if p <= 1:
                break
            out = subprocess.run(["ps", "-o", "ppid=,tty=,comm=", "-p", str(p)], capture_output=True, text=True,
                                 timeout=5).stdout.strip()
            if not out:
                break
            ppid, ptty, comm = (out.split(None, 2) + ["", ""])[:3]
            name = os.path.basename(comm)
            if name == "tmux" or name.startswith("tmux:"):
                if ptty.strip("?") == "":  # the tmux server has no terminal: the tty is a tmux pane, whatever shows it
                    drv = DRIVERS["tmux"]
                    break
                p = int(ppid)  # a tmux client: the tty is a terminal tab that shows tmux; go on up to its app
                continue
            if name.startswith("iTerm"):
                drv = DRIVERS["iterm"]
                break
            if name == "Terminal" or "/Terminal.app/" in comm:
                drv = DRIVERS["terminal"]
                break
            p = int(ppid)
    except Exception:
        pass
    if pid:
        if len(_of) > 500:
            _of.clear()
        _of[(tty, pid)] = drv
    return drv


# ---- the terminal tab in front, watched while the board is open ----

_front: dict = {"tty": None, "front": False, "order": []}  # the tab in front, whether its terminal is the frontmost app, ttys in tab order
_front_cv = threading.Condition()
# one long-lived osascript asks four times a second and prints a line only when the answer changes:
# "front tty|frontmost app|ttys of all tabs, iTerm2's then Terminal's, in window and tab order".
# The front tab is the frontmost terminal's, else iTerm2's, else Terminal's.
_FRONT_SCRIPT = '''set prev to ""
repeat
  try
    tell application "System Events" to set fr to (name of first process whose frontmost is true)
    set ti to ""
    set tm to ""
    set ord to {}
    if application "iTerm2" is running then
      try
        tell application "iTerm2"
          if (count of windows) > 0 then set ti to tty of current session of current window
          set ord to ord & (tty of sessions of tabs of windows)
        end tell
      end try
    end if
    if application "Terminal" is running then
      try
        tell application "Terminal"
          if (count of windows) > 0 then set tm to tty of selected tab of front window
          set ord to ord & (tty of tabs of windows)
        end tell
      end try
    end if
    if fr is "Terminal" or ti is "" then
      set tt to tm
    else
      set tt to ti
    end if
    set AppleScript's text item delimiters to ","
    set cur to tt & "|" & fr & "|" & (ord as text)
  on error
    set cur to "||"
  end try
  if cur is not prev then
    log cur
    set prev to cur
  end if
  delay 0.25
end repeat'''
FRONT_APPS = {d.app for d in DRIVERS.values() if d.key != "tmux"}


_raw_front = {"tty": None}  # the front tab as the terminal app sees it (for tmux, the client's tab)


def _set_front(tty, is_front, order=None):
    _raw_front["tty"] = tty or None
    pane = DRIVERS["tmux"].active_pane(tty) if tty else None  # a tab showing tmux: the session is in its active pane
    with _front_cv:
        _front.update(tty=pane or tty or None, front=is_front, **({} if order is None else {"order": order}))
        _front_cv.notify_all()


def _follow_tmux(active):
    """While the front tab shows tmux, follow switches between its windows and panes (the terminal app sees none)."""
    while True:
        time.sleep(1)
        raw = _raw_front["tty"]
        if not active() or not raw or not DRIVERS["tmux"]._bin():
            continue
        pane = DRIVERS["tmux"].active_pane(raw)
        if pane and pane != _front["tty"]:
            with _front_cv:
                _front["tty"] = pane
                _front_cv.notify_all()


def watch_front(active):
    """Keep the osascript watcher running while active() (the board is open in a browser), else stop it."""
    threading.Thread(target=_follow_tmux, args=(active,), daemon=True).start()
    while True:
        if not active():
            time.sleep(1)
            continue
        p = subprocess.Popen(["osascript", "-e", _FRONT_SCRIPT], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        threading.Thread(target=ITerm.worker.warm, daemon=True).start()  # the first click is as fast as the next

        def stopper():
            while p.poll() is None:
                if not active():
                    p.kill()
                time.sleep(2)
        threading.Thread(target=stopper, daemon=True).start()
        for line in p.stderr:  # "log" writes to stderr, one line per change
            tty, app, order = (line.strip().split("|", 2) + ["", ""])[:3]
            _set_front(tty, app in FRONT_APPS, [t for t in order.split(",") if t])
        p.wait()
        _set_front(None, False, [])
        time.sleep(3)


def front():
    return dict(_front)


def wait_front(tty, is_front, timeout=25):
    """The front tab once it differs from what the page shows (tty, is_front), or after timeout."""
    with _front_cv:
        _front_cv.wait_for(lambda: (_front["tty"] or "", _front["front"]) != (tty or "", is_front), timeout)
        return dict(_front)
