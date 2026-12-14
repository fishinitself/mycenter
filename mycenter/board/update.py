"""CFG-15: the board's version and its updates: the version that runs, how it was installed (the Claude Code plugin or
a folder of its own), a newer plugin version already on disk, and whether the plugin's marketplace updates by itself.
And a restart on the newer version, as a new session's start hook does.
CFG-18: once a day, the version on the plugin's channel on GitHub (one file read, nothing about the user sent), and
the update on the user's word: Claude Code fetches it, then the restart."""
import json, os, shutil, subprocess, sys, threading, time

from mycenter.services import connections
from mycenter.settings import config, i18n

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


RAW = "https://raw.githubusercontent.com/{repo}/{ref}/.claude-plugin/plugin.json"
DAY = 24 * 3600
_gh = {"at": 0.0, "channel": None, "version": None, "loaded": False}  # CFG-18: the last read of the channel on GitHub
_gh_lock = threading.Lock()


def channel(home=None):
    """CFG-18: "repo@ref" of the plugin's marketplace on GitHub (ref: the branch it was added with, #release; HEAD:
    the repository's default branch), or None when it comes from elsewhere or is not installed so."""
    try:
        with open(os.path.join(home or config.CLAUDE_HOME, "plugins", "known_marketplaces.json")) as f:
            src = (json.load(f).get("mycenter") or {}).get("source") or {}
    except Exception:
        return None
    repo = src.get("repo")
    if src.get("source") != "github" or not isinstance(repo, str) or repo.count("/") != 1:
        return None
    return repo + "@" + (src.get("ref") or "HEAD")


def _gh_file():
    return os.path.join(config.DATA, "update.json")


def _gh_load():
    if not _gh["loaded"]:
        _gh["loaded"] = True
        try:
            with open(_gh_file()) as f:
                d = json.load(f)
            _gh.update(at=float(d.get("at") or 0), channel=d.get("channel"), version=d.get("version"))
        except Exception:
            pass


def check(now=False, home=None, fetch=None, root=ROOT):
    """CFG-18: read the version on the channel, at most once a day unless now; on an error keep the last one and say
    nothing. Off with "update_check": false, and for a board that is not the plugin (a folder, the demo). -> version"""
    if not config.get().get("update_check", True) or info_kind(root, home) != "plugin":
        return None
    ch = channel(home)
    if not ch:
        return None
    with _gh_lock:
        _gh_load()
        if not now and _gh["channel"] == ch and time.time() - _gh["at"] < DAY:
            return _gh["version"]
        try:
            repo, ref = ch.split("@")
            v = (fetch or connections.public_json)(RAW.format(repo=repo, ref=ref)).get("version")
            if not _ver(v):
                raise ValueError(v)
        except Exception:
            return _gh["version"] if _gh["channel"] == ch else None
        _gh.update(at=time.time(), channel=ch, version=v)
        try:
            with config.private_open(_gh_file()) as f:
                json.dump({"at": _gh["at"], "channel": ch, "version": v}, f)
        except OSError:
            pass
        _cache["info"] = None
        return v


def info_kind(root=ROOT, home=None):
    return "plugin" if os.path.realpath(root).startswith(os.path.realpath(plugin_dir(home)) + os.sep) else "folder"  # /var is /private/var


def watch():
    """CFG-18: the daily read, a minute after the start (the board starts again often) and then every hour's look."""
    def run():
        time.sleep(60)
        while True:
            try:
                check()
            except Exception:
                pass
            time.sleep(3600)
    threading.Thread(target=run, daemon=True).start()


def info(root=ROOT, home=None):
    """{version, kind: "plugin" | "folder", newer: a newer plugin version on disk or None, auto_update,
    out: a newer version on GitHub, not yet on disk (CFG-18), or None}."""
    now = time.time()
    if _cache["info"] is not None and now - _cache["at"] < 60 and root == ROOT and home is None:
        return _cache["info"]
    v = version(root)
    kind = info_kind(root, home)
    nv, _ = newest_installed(home) if kind == "plugin" else (None, None)
    newer = nv if nv and _ver(nv) > _ver(v) else None
    with _gh_lock:
        _gh_load()
        gv = _gh["version"] if _gh["channel"] and _gh["channel"] == channel(home) else None
    # one strip: a version already on disk wins (Restart now); one on GitHub only when newer than both
    out_v = gv if kind == "plugin" and not newer and config.get().get("update_check", True) and gv and _ver(gv) > max(_ver(v), _ver(nv)) else None
    ch = channel(home) if kind == "plugin" else None
    out = {"version": v, "kind": kind, "newer": newer, "auto_update": auto_update(home), "out": out_v,
           "can_check": bool(ch) and config.get().get("update_check", True) is not False,
           "notes": "https://github.com/%s/releases" % ch.split("@")[0] if ch else None}
    if root == ROOT and home is None:
        _cache.update(at=now, info=out)
    return out


def download(save, run=None):
    """CFG-18: on the user's word: Claude Code updates the marketplace, then the plugin; then the board starts again on
    the new version. A failure gives claude's own last line."""
    exe = os.environ.get("MYCENTER_CLAUDE_CLI") or "claude"
    exe = shutil.which(exe) or exe  # claude.cmd on Windows
    for args in (["plugin", "marketplace", "update", "mycenter"], ["plugin", "update", "mycenter@mycenter"]):
        try:
            r = (run or subprocess.run)([exe] + args, capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as x:
            raise i18n.UserError("update_failed", error=config.err_text(x))
        if r.returncode:
            last = [ln for ln in ((r.stderr or "") + "\n" + (r.stdout or "")).splitlines() if ln.strip()]
            raise i18n.UserError("update_failed", error=(last[-1] if last else "exit %d" % r.returncode).strip()[:300])
    _cache["info"] = None
    return restart(save)


def restart(save):
    """Start the board from the newest plugin version on disk and leave: the new one waits a moment for the port.
    save: called before leaving (the index). The data folder is the same; the sessions go on."""
    nv, d = newest_installed()
    if not nv or _ver(nv) <= _ver(version()):
        return {"result": "current"}
    log = os.path.join(config.DATA, "server.log")
    starter = ("import os, subprocess, sys, time; time.sleep(1.5); os.chdir(sys.argv[1]); "
               "log = open(os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a'); "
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
