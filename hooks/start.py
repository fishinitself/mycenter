#!/usr/bin/env python3
"""Start the MY CENTER server in the background if nothing listens on its port; called by the plugin's SessionStart
hook (not by a command: commands run in the session's sandbox, which may block the port and ~/.mycenter).
--open also opens the board in the browser and prints its address (for a manual start); --login starts it as the
LaunchAgent does at login (CX-19), whatever "autostart" says.

Prints nothing without --open (a SessionStart hook's output goes into Claude's context) and returns at once: the server
runs detached from the session, with its output in the data directory's server.log. Claude Code and Codex run this
same hook, each from its own copy of the plugin (CX-18): it starts the newest version installed in either copy, and
a running server is left alone, except one started from an older installed version, which is replaced. "autostart": false in config.json stops the
hook from starting it (--open still does). Each run is noted in hook.json in the data directory."""
import glob, json, os, re, signal, socket, subprocess, sys, time, urllib.request, webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DEFAULT_HOME = os.path.join(os.path.expanduser("~"), ".mycenter")
DATA = os.environ.get("MYCENTER_HOME") or DEFAULT_HOME
URL = f"http://127.0.0.1:{PORT}"
CACHE = os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "plugins", "cache")
CODEX_CACHE = os.path.join(os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex"), "plugins", "cache")
CACHES = (CACHE, CODEX_CACHE)  # CX-18: each agent's copy of the plugin, one folder per version


def version_of(root):
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
            return tuple(int(x) for x in json.load(f)["version"].split("."))
    except Exception:
        return ()


def listening():
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=0.5).close()
        return True
    except OSError:
        return False


def running():
    """The running server's {root, pid}, or None when it does not say (older server, or still indexing)."""
    try:
        with urllib.request.urlopen(URL + "/api/version", timeout=1) as r:
            return json.load(r)
    except Exception:
        return None


def in_cache(path):
    path = os.path.realpath(path)
    return any(path.startswith(os.path.realpath(c) + os.sep) for c in CACHES)


def copy_of(root):
    """Whose copy of the plugin a folder is: "claude", "codex", or None (a checkout)."""
    root = os.path.realpath(root)
    return next((n for n, c in (("claude", CACHE), ("codex", CODEX_CACHE)) if root.startswith(os.path.realpath(c) + os.sep)), None)


def newest():
    """CX-18: the folder of the newest version installed in either agent's copy that can run a board; this hook's own
    folder on a tie, and always when it runs from elsewhere (a git checkout, --plugin-dir)."""
    if not in_cache(ROOT):
        return ROOT
    roots = [os.path.dirname(p) for c in CACHES for p in glob.glob(os.path.join(c, "*", "mycenter", "*", "server.py"))]
    return max(roots + [ROOT], key=lambda r: (version_of(r), r == ROOT))


def autostart():
    try:
        with open(os.path.join(DATA, "config.json")) as f:
            return json.load(f).get("autostart", True) is not False
    except Exception:
        return True


def spawn(home=None, root=None):
    """Start the server detached; home: the data directory it uses (default: this hook's, MYCENTER_HOME or ~/.mycenter);
    root: the plugin folder it runs from (default: this hook's)."""
    home, root = home or DATA, root or ROOT
    os.makedirs(home, mode=0o700, exist_ok=True)  # SEC-7: the server narrows what is already there when it starts
    log = open(os.open(os.path.join(home, "server.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab")
    env = {k: v for k, v in os.environ.items()  # not a child of this session: neither Claude's nor Codex's
           if not k.startswith("CLAUDE") and (not k.startswith("CODEX") or k == "CODEX_HOME")}
    env["MYCENTER_HOME"] = home
    kw = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": log, "cwd": root, "env": env, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, os.path.join(root, "server.py")], **kw)


def home_of(pid):
    """The data directory of a running server that does not say it (an older version): MYCENTER_HOME in its
    environment, else the default; None when its environment cannot be read."""
    pid = int(pid)
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:  # Linux
            env = dict(x.split(b"=", 1) for x in f.read().split(b"\0") if b"=" in x)
        home = env.get(b"MYCENTER_HOME")
        return home.decode() if home else DEFAULT_HOME
    except OSError:
        pass
    try:  # macOS: ps shows a process's environment after its command (-E), for the user's own processes
        out = subprocess.run(["ps", "-wwE", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    if not out.strip():
        return None
    m = re.search(r"(?:^|\s)MYCENTER_HOME=(\S+)", out)
    return m.group(1) if m else DEFAULT_HOME


def replace_older(target=None):
    """Stop a server started from an installed version older than target (the newest installed, CX-18: in either
    agent's copy, a folder already deleted counts as the oldest); returns the data directory it used,
    for its replacement (a session started without MYCENTER_HOME must not move a test board onto ~/.mycenter), or
    None when nothing was stopped. A server run from anywhere else (a git checkout, --plugin-dir) is never touched."""
    target = target or ROOT
    if not in_cache(target):
        return None
    info = running()
    if not info or not info.get("root") or not in_cache(info["root"]):
        return None
    if os.path.realpath(info["root"]) == os.path.realpath(target) or version_of(info["root"]) >= version_of(target):
        return None
    if not info.get("home"):
        info["home"] = home_of(info["pid"])  # read before it stops
    try:
        os.kill(int(info["pid"]), signal.SIGTERM)
    except Exception:
        return None
    for _ in range(30):
        if not listening():
            return info.get("home") or DATA
        time.sleep(0.1)
    return None


def note(action):
    """What the last run did and in which kind of session: shows that the hook fires (in the Claude app too)."""
    try:
        with open(os.open(os.path.join(DATA, "hook.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action, "root": ROOT, "copy": copy_of(ROOT),
                       "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT")}, f)
    except OSError:
        pass


def main():
    show = "--open" in sys.argv
    login = "--login" in sys.argv
    action = "running"
    root = newest()
    if listening():
        home = replace_older(root)
        if home:
            spawn(home, root)
            action = "replaced"
    elif show or login or autostart():
        spawn(root=root)
        action = "started"
    else:
        action = "autostart off"
    note(action)
    if show:
        for _ in range(50):  # the server takes the port at once, before it indexes the transcripts
            if listening():
                break
            time.sleep(0.1)
        webbrowser.open(URL)
        print(URL)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if "--open" in sys.argv:
            raise
