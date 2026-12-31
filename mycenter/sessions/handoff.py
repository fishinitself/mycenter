"""A handoff for a new session that takes one object (an issue key) out of a session: why it came up there and what
is known. At once: the parent's recap and the passages of its transcript that mention the key. In the background:
a fork of the parent, which knows its whole history, writes the handoff (claude -p --resume <parent> --fork-session
on a cheap model, nothing saved to disk; the parent is not touched). The page shows the first and swaps in the second."""
import json, os, subprocess, threading, time

from . import core
from ..settings import i18n
from ..settings import config as cfgmod
from ..services import connections, modelgate

TIMEOUT = 120  # seconds for the fork; then the excerpts stay
LANG_NAME = {"ru": "Russian", "en": "English", "id": "Indonesian", "el": "Greek"}
_jobs: dict = {}  # (sid, key) -> {"state": running|done|failed, "text", "error", "started"}
_lock = threading.Lock()


def excerpts(path, key, name, recap, lang, limit=5, width=320):
    """The draft: where the session is, then the passages that mention the key (the first one, where it came up, and the latest).
    Without a key (#496: the whole session handed over) it is where the session is alone."""
    hits = []
    try:
        if not key:
            raise OSError("the whole session: no passages")
        with open(path, errors="ignore", encoding="utf-8") as f:
            for line in f:
                if key not in line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("type") not in ("user", "assistant"):
                    continue
                text = core._text_of((rec.get("message") or {}).get("content"))
                i = text.find(key)
                if i < 0:
                    continue
                a = max(0, i - width // 2)
                s = " ".join(text[a:a + width].split())
                hits.append(("…" if a else "") + s + ("…" if a + width < len(text) else ""))
    except OSError:
        pass
    picked = hits[:1] + [h for h in hits[1:][-(limit - 1):] if h != hits[0]] if hits else []
    out = [i18n.text("handoff_from", lang, name=name)]
    if recap:
        out.append(recap.strip())
    if picked:
        out.append(i18n.text("handoff_mentions", lang, key=key))
        out += ["- " + h for h in picked]
    return "\n".join(out)


def start_dir(path, fallback=None):
    """Where the fork must run: the folder the session started in (claude --resume looks the session up by its project
    folder; the last folder it worked in may be another one, or gone)."""
    try:
        with open(path, errors="ignore", encoding="utf-8") as f:
            for line in f:
                if '"cwd"' in line:
                    try:
                        d = json.loads(line).get("cwd")
                    except ValueError:
                        continue
                    if d:
                        return d if os.path.isdir(d) else None
    except OSError:
        pass
    return fallback if fallback and os.path.isdir(fallback) else None


def prompt(key, lang):
    if not key:  # #496: the whole session goes on in a new one
        return ("Write a short handoff (5-12 lines) for a new, separate Claude Code session that will carry on this session's work: "
                "the goal, what was decided and done, where it stopped and what comes next, the repository, branch, files, PRs and "
                f"commands that matter, and open questions. Plain text, no preamble. Write it in {LANG_NAME.get(lang, 'English')}. "
                "Only write the handoff; do not continue this session's work.")
    return (f"Write a short handoff (5-10 lines) for a new, separate Claude Code session that will work on {key} on its own: "
            f"why {key} came up here, what was decided or done for it, the repository, branch, files, PRs and commands that matter, "
            f"and open questions. Plain text, no preamble. Write it in {LANG_NAME.get(lang, 'English')}. "
            f"Only write the handoff; do not continue this session's work.")


def model():
    return cfgmod.get().get("handoff_model") or "haiku"


def _run(sid, key, cwd, lang):
    job = _jobs[(sid, key)]
    try:  # a fork of the session writes it, from the session's conversation; SEC-16: without the project's settings
        text, _ = modelgate.call(connections.helper.ask, prompt(key, lang), model(), TIMEOUT, fork_of=sid, cwd=cwd, purpose="handoff")
        job.update(state="done", text=text)
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as ex:  # no claude, a timeout, a bad answer: the excerpts stay
        job.update(state="failed", error=str(ex)[:300])


def start(sid, key, cwd, lang):
    """Start the fork for (sid, key) unless one runs or finished in the last 10 minutes; returns the job."""
    with _lock:
        job = _jobs.get((sid, key))
        if job and (job["state"] == "running" or (job["state"] == "done" and time.time() - job["started"] < 600)):  # a failure may be retried
            return dict(job)
        job = _jobs[(sid, key)] = {"state": "running", "text": "", "error": "", "started": time.time()}
    threading.Thread(target=_run, args=(sid, key, cwd, lang), name="handoff", daemon=True).start()
    return dict(job)


def status(sid, key):
    job = _jobs.get((sid, key))
    return dict(job) if job else {"state": "none"}
