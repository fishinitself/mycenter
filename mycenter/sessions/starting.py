"""S-21 (#245): a session the board started in a terminal that has not come up: what it waits for. The launch line
writes its tab's tty here first; while Claude Code has not registered the session, the board reads that tab's screen
and names what is on it: the question to trust the folder, a login, the usage limit, a settings error, no claude.
The board never answers any of them: the user does, in the terminal."""
import os, re, time

from ..settings.config import DATA
from . import terminals

DIR = os.path.join(DATA, "starting")
QUIET = 5      # seconds before the screen is read: a start that goes well is not looked at
KEEP = 600     # a start older than this is forgotten
SCREEN_TTL = 4  # a tab's screen is read at most this often
_screens: dict = {}

# what the screen says, first match wins
KINDS = [
    ("trust", re.compile(r"trust the files|Do you trust|trust this folder", re.I)),
    ("login", re.compile(r"Select login method|/login|Invalid API key|not logged in|OAuth", re.I)),
    ("limit", re.compile(r"usage limit|limit reached|rate limit", re.I)),
    ("settings", re.compile(r"Settings Error|Invalid settings|settings\.json", re.I)),
    ("missing", re.compile(r"command not found: claude|claude: (command )?not found|no such file or directory: claude", re.I)),
]


def path(sid):
    return os.path.join(DIR, re.sub(r"[^\w-]", "", sid) + ".tty")


def prefix(sid):
    """The start of the launch line: it writes the tab's tty for the board (a shell that can't is no harm)."""
    os.makedirs(DIR, exist_ok=True)
    return "tty > " + path(sid) + " 2>/dev/null; "


def kind_of(text):
    for k, rx in KINDS:
        if rx.search(text or ""):
            return k
    return "starting"


def _screen(tty, now):
    kept = _screens.get(tty)
    if kept and now - kept[0] < SCREEN_TTL:
        return kept[1]
    try:
        text = terminals.of_tty(tty).screen(tty) or ""
    except Exception:  # noqa: BLE001  a tab that is gone, a terminal that can't be read
        text = ""
    _screens[tty] = (now, text)
    return text


def waiting(live_ids, now=None):
    """{sid: {"why": kind, "tty": tty, "since": t}} for the sessions started here that are not live yet."""
    now = now or time.time()
    out = {}
    try:
        names = os.listdir(DIR)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".tty"):
            continue
        p, sid = os.path.join(DIR, n), n[:-4]
        try:
            age = now - os.path.getmtime(p)
            if sid in live_ids or age > KEEP:
                os.remove(p)  # it came up, or it is long gone
                continue
            with open(p, encoding="utf-8") as f:
                tty = f.read().strip()
        except OSError:
            continue
        if age < QUIET or not tty.startswith("/dev/"):
            continue
        out[sid] = {"why": kind_of(_screen(tty, now)), "tty": tty, "since": now - age}
    return out
