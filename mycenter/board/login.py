"""CX-19 (#273): the board starts at login with no agent: the "login_start" setting, macOS only. On, the board writes a
LaunchAgent (RunAtLoad, no KeepAlive: the board, the start hook and Restart share the port) that runs a small launcher
in the data directory; the launcher picks the newest version installed in either agent's copy of the plugin (CX-18), or
the folder the board ran from when it is not the plugin, and runs its start hook with --login. Off, both go. The board
writes nothing else of the system's and calls no launchctl: the LaunchAgent runs at the next login.
A LaunchAgent made for another data directory (a test's, the demo's) is never removed or replaced from here."""
import os, plistlib, sys, threading, time

from mycenter.settings import config, confgate

LABEL = "mycenter.board"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

LAUNCHER = '''"""MY CENTER at login (CX-19): run the start hook of the newest installed version. Written by the board."""
import glob, json, os, sys

HOME = os.path.expanduser("~")
CACHES = [os.environ.get("CLAUDE_CODE_PLUGIN_CACHE_DIR") or os.path.join(HOME, ".claude", "plugins", "cache"),
          os.path.join(os.environ.get("CODEX_HOME") or os.path.join(HOME, ".codex"), "plugins", "cache")]
FOLDER = %r


def ver(root):
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
            return tuple(int(x) for x in json.load(f)["version"].split("."))
    except Exception:
        return ()


roots = [os.path.dirname(os.path.dirname(p)) for c in CACHES for p in glob.glob(os.path.join(c, "*", "mycenter", "*", "hooks", "start.py"))]
roots = [r for r in roots + [FOLDER] if r and os.path.isfile(os.path.join(r, "hooks", "start.py"))]
if roots:
    hook = os.path.join(max(roots, key=ver), "hooks", "start.py")
    os.execv(sys.executable, [sys.executable, hook, "--login"])
'''


def plist_path(home=None):
    return os.path.join(home or config.HOME, "Library", "LaunchAgents", LABEL + ".plist")


def launcher_path():
    return os.path.join(config.DATA, "login-start.py")


def wanted(cfg=None, plat=None):
    return (plat or sys.platform) == "darwin" and (cfg if cfg is not None else config.get()).get("login_start") is True


def _folder():
    """The board's own folder when it is not an agent's copy of the plugin (a checkout): the launcher falls back on it."""
    from mycenter.board import update
    return None if update.info_kind() == "plugin" else ROOT


def _path(path=None):
    """The PATH for login: launchd's lacks Homebrew's (claude, codex, gh). The board's own, without what belongs to one
    session or one version (an agent's folders, temporary ones) and folders that are not there; the usual ones last."""
    skip = ("/.claude/", "/.codex/", "/tmp/", "/private/tmp/", "/var/folders/", "/var/run/")
    out = []
    for d in (path if path is not None else os.environ.get("PATH", "")).split(os.pathsep) + \
            ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]:
        if d and d not in out and not any(x in d + "/" for x in skip) and os.path.isdir(d):
            out.append(d)
    return os.pathsep.join(out)


def _plist():
    env = {"PATH": _path(), "MYCENTER_HOME": config.DATA}
    for k in ("CODEX_HOME", "CLAUDE_CODE_PLUGIN_CACHE_DIR", "MYCENTER_PORT"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    log = os.path.join(config.DATA, "login.log")
    return {"Label": LABEL, "ProgramArguments": [sys.executable, launcher_path()], "RunAtLoad": True,
            "EnvironmentVariables": env, "StandardOutPath": log, "StandardErrorPath": log}


def _ours(path):
    """The LaunchAgent at path was made for this board's data directory."""
    try:
        with open(path, "rb") as f:
            return (plistlib.load(f).get("EnvironmentVariables") or {}).get("MYCENTER_HOME") == config.DATA
    except Exception:
        return False


def _write(path, data):  # private: the LaunchAgent too (launchd reads it as the user)
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def sync(cfg=None, plat=None, home=None):
    """Make the LaunchAgent match the setting: "on", "off", or "other" (one of another data directory stays)."""
    path = plist_path(home)
    if wanted(cfg, plat):
        if os.path.exists(path) and not _ours(path):
            return "other"
        _write(launcher_path(), (LAUNCHER % _folder()).encode())
        _write(path, plistlib.dumps(_plist()))
        return "on"
    if os.path.exists(path):
        if not _ours(path):
            return "other"
        os.remove(path)
    if os.path.exists(launcher_path()):
        os.remove(launcher_path())
    return "off"


def watch():
    """At the start and after each change of the config (the page, a tool, by hand)."""
    def run():
        seen = None
        while True:
            try:
                v = confgate.mtime_version()
                if v != seen:
                    seen = v
                    sync()
            except Exception:
                pass
            time.sleep(10)
    threading.Thread(target=run, daemon=True).start()
