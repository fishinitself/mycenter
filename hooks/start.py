#!/usr/bin/env python3
"""Start the MY CENTER server in the background if nothing listens on its port; called by the plugin's SessionStart
hook (not by a command: commands run in the session's sandbox, which may block the port and ~/.mycenter).
--open also opens the board in the browser and prints its address (for a manual start).

Prints nothing without --open (a SessionStart hook's output goes into Claude's context) and returns at once: the server
runs detached from the session, with its output in the data directory's server.log. A running server is left alone,
except one started from an older version of this plugin, which is replaced. "autostart": false in config.json stops the
hook from starting it (--open still does). Each run is noted in hook.json in the data directory."""
import json, os, re, signal, socket, subprocess, sys, time, urllib.request, webbrowser

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(os.environ.get("MYCENTER_PORT", "7777"))
DEFAULT_HOME = os.path.join(os.path.expanduser("~"), ".mycenter")
DATA = os.environ.get("MYCENTER_HOME") or DEFAULT_HOME
URL = f"http://127.0.0.1:{PORT}"
CACHE = os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "plugins", "cache")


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
    path, cache = os.path.realpath(path), os.path.realpath(CACHE)
    return path.startswith(cache + os.sep)


def autostart():
    try:
        with open(os.path.join(DATA, "config.json")) as f:
            return json.load(f).get("autostart", True) is not False
    except Exception:
        return True


def spawn(home=None):
    """Start the server detached; home: the data directory it uses (default: this hook's, MYCENTER_HOME or ~/.mycenter)."""
    home = home or DATA
    os.makedirs(home, mode=0o700, exist_ok=True)  # SEC-7: the server narrows what is already there when it starts
    log = open(os.open(os.path.join(home, "server.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "ab")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}  # not a child of this session
    env["MYCENTER_HOME"] = home
    kw = {"stdin": subprocess.DEVNULL, "stdout": log, "stderr": log, "cwd": ROOT, "env": env, "close_fds": True}
    if os.name == "nt":
        kw["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, os.path.join(ROOT, "server.py")], **kw)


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


def replace_older():
    """Stop a server started from an older installed version of this plugin; returns the data directory it used,
    for its replacement (a session started without MYCENTER_HOME must not move a test board onto ~/.mycenter), or
    None when nothing was stopped. A server run from anywhere else (a git checkout, --plugin-dir) is never touched."""
    if not in_cache(ROOT):
        return None
    info = running()
    if not info or not info.get("root") or not in_cache(info["root"]):
        return None
    if os.path.realpath(info["root"]) == os.path.realpath(ROOT) or version_of(info["root"]) >= version_of(ROOT):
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
            json.dump({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "action": action, "root": ROOT,
                       "entrypoint": os.environ.get("CLAUDE_CODE_ENTRYPOINT")}, f)
    except OSError:
        pass


def main():
    show = "--open" in sys.argv
    action = "running"
    if listening():
        home = replace_older()
        if home:
            spawn(home)
            action = "replaced"
    elif show or autostart():
        spawn()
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
