"""CFG-15: the board's version and its updates, from this computer alone (no network): the version that runs, how it
was installed (the Claude Code plugin or a folder of its own), a newer plugin version already on disk, and whether the
plugin's marketplace updates by itself. And a restart on the newer version, as a new session's start hook does."""
import json, os, subprocess, sys, threading, time

from mycenter.settings import config

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_cache = {"at": 0.0, "info": None}


def _ver(v):
    try:
        return tuple(int(x) for x in str(v).split("."))
    except ValueError:
        return ()


def version(root=ROOT):
    try:
        with open(os.path.join(root, ".claude-plugin", "plugin.json")) as f:
            return json.load(f)["version"]
    except Exception:
        return None


def plugin_dir(home=None):
    """Where Claude Code keeps the plugin's versions, one folder each."""
    return os.path.join(home or config.CLAUDE_HOME, "plugins", "cache", "mycenter", "mycenter")


def newest_installed(home=None):
    """(version, folder) of the newest plugin version on disk that can run a board, or (None, None)."""
    d = plugin_dir(home)
    try:
        vs = [v for v in os.listdir(d) if _ver(v) and os.path.isfile(os.path.join(d, v, "server.py"))]
    except OSError:
        return None, None
    if not vs:
        return None, None
    v = max(vs, key=_ver)
    return v, os.path.join(d, v)


def auto_update(home=None):
    """Whether Claude Code updates the plugin's marketplace by itself: True or False, None when it is not installed so.
    A marketplace of a third party (this one) is off unless the user turned it on."""
    try:
        with open(os.path.join(home or config.CLAUDE_HOME, "plugins", "known_marketplaces.json")) as f:
            m = json.load(f).get("mycenter")
    except Exception:
        return None
    return None if m is None else bool(m.get("autoUpdate"))


def info(root=ROOT, home=None):
    """{version, kind: "plugin" | "folder", newer: a newer plugin version on disk or None, auto_update}."""
    now = time.time()
    if _cache["info"] is not None and now - _cache["at"] < 60 and root == ROOT and home is None:
        return _cache["info"]
    v = version(root)
    kind = "plugin" if os.path.realpath(root).startswith(os.path.realpath(plugin_dir(home)) + os.sep) else "folder"  # /var is /private/var
    nv, _ = newest_installed(home) if kind == "plugin" else (None, None)
    out = {"version": v, "kind": kind, "newer": nv if nv and _ver(nv) > _ver(v) else None, "auto_update": auto_update(home)}
    if root == ROOT and home is None:
        _cache.update(at=now, info=out)
    return out


def restart(save):
    """Start the board from the newest plugin version on disk and leave: the new one waits a moment for the port.
    save: called before leaving (the index). The data folder is the same; the sessions go on."""
    nv, d = newest_installed()
    if not nv or _ver(nv) <= _ver(version()):
        return {"result": "current"}
    log = os.path.join(config.DATA, "server.log")
    starter = ("import os, subprocess, sys, time; time.sleep(1.5); os.chdir(sys.argv[1]); "
               "log = open(sys.argv[2], 'a'); "
               "subprocess.Popen([sys.executable, 'server.py'], stdout=log, stderr=log, stdin=subprocess.DEVNULL, "
               "start_new_session=os.name != 'nt')")
    subprocess.Popen([sys.executable, "-c", starter, d, log], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")

    def leave():
        try:
            save()
        finally:
            os._exit(0)
    threading.Timer(0.5, leave).start()
    return {"result": "restarting", "version": nv}
