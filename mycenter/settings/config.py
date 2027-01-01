"""User configuration: ~/.mycenter/config.json (see config.example.json). Nothing org-specific lives in code."""
import base64, contextlib, hashlib, json, os, re, shutil, stat, subprocess, sys, threading, time

HOME = os.path.expanduser("~")
DATA = os.environ.get("MYCENTER_HOME") or os.path.join(HOME, ".mycenter")
CLAUDE_HOME = os.environ.get("MYCENTER_CLAUDE_HOME") or os.path.join(HOME, ".claude")  # DEMO-1: the demo's own Claude home


def private_open(path, mode="w", **kw):
    """SEC-7: open a file of the data directory for writing, readable by the user only: created 0600, and narrowed
    when it was there with wider rights. mode: "w", "a" or their "b" forms."""
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if "a" in mode else os.O_TRUNC) | getattr(os, "O_BINARY", 0) * ("b" in mode)
    fd = os.open(path, flags, 0o600)
    if os.name != "nt":
        m = stat.S_IMODE(os.fstat(fd).st_mode)
        if m & 0o077:
            os.fchmod(fd, m & ~0o077)
    if "b" not in mode:
        kw.setdefault("encoding", "utf-8")  # ARCH-18 (#770): the board's files are UTF-8 on every system
    return os.fdopen(fd, mode, **kw)


def read_open(path):
    """ARCH-18 (#770): a file the board wrote, as text to read (json.load, read()), by read_text: UTF-8, or an older
    board's file in the Windows code page. OSError when it is not there."""
    import io
    return io.StringIO(read_text(path))


def private_dir(path):
    """SEC-7: a directory of the board's data, the data directory itself included: only for the user (0700)."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    if os.name != "nt":
        m = stat.S_IMODE(os.stat(path).st_mode)
        if m & 0o077:
            os.chmod(path, m & ~0o077)


def narrow(root=None):
    """SEC-7: take the group's and others' rights off everything in the data directory (a board started on files an
    older version wrote with wider rights). Links are not followed; the owner's own rights stay as they are."""
    if os.name == "nt":
        return
    for base, dirs, files in os.walk(root or DATA):
        for name in [""] + dirs + files:
            p = os.path.join(base, name) if name else base
            try:
                st = os.lstat(p)
                if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o077 and st.st_uid == os.getuid():
                    os.chmod(p, stat.S_IMODE(st.st_mode) & ~0o077)
            except OSError:
                pass


# SEC-8: how long what the board leaves in its data directory is kept: a prompt handed to a new session (it is read
# when the session starts, or when the user sends it in the Claude app), Exchange's request file of a call that was
# cut off (it is removed after the call), a temporary file of a write that was cut off (it is renamed at once)
LEFTOVERS = (("prompts", ".md", 3 * 86400), ("", "ews-*.xml", 3600), ("", "*.tmp", 86400))


def clean_leftovers(now=None, root=None):
    """SEC-8: remove what the board left behind and no longer needs; -> the names removed. Only regular files of its
    own patterns, never a link."""
    import fnmatch
    now, root, gone = now or time.time(), root or DATA, []
    for sub, pattern, keep in LEFTOVERS:
        d = os.path.join(root, sub) if sub else root
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for name in names:
            if not fnmatch.fnmatch(name, pattern if "*" in pattern else "*" + pattern):
                continue
            p = os.path.join(d, name)
            try:
                st = os.lstat(p)
                if stat.S_ISREG(st.st_mode) and now - st.st_mtime > keep:
                    os.remove(p)
                    gone.append(os.path.join(sub, name) if sub else name)
            except OSError:
                pass
    return gone


private_dir(DATA)
PATH = os.path.join(DATA, "config.json")

# Generic defaults: the board works with no config at all (sessions, archive, iTerm2 or Terminal);
# Jira, Bitbucket, GitHub and TeamCity features switch on when they are configured.
DEFAULTS = {
    "roots": ["~"],                # project picker: these directories and their subdirectories
    "key_prefixes": [],            # issue keys recognised in transcripts; empty = any KEY-123
    "key_ignore": [],              # prefixes that are never issue keys, even of a real project (a spec's rule ids)
    "dir_by_prefix": {},           # default working directory for "new session from issue", per key prefix
    "jira": [],                    # [{url, prefixes: ["SD"] | ["*"], user, password}]; "$NAME" = env variable
    "picker": [],                  # task picker groups: [{title, jira, jql, board?, exclude_previous?}]
    "bitbucket": None,             # {url, user, password}
    "github": {"cli": "gh"},       # PRs by branch via the gh CLI; null to switch off
    "teamcity": None,              # {url, cli: "teamcity"}
    "gitlab": None,                # [{url, token: "$NAME" | "keychain:NAME"}]
    "gitea": None,                 # [{url, token: "$NAME" | "keychain:NAME"}]: Gitea, Forgejo, Codeberg
    "jenkins": None,               # [{url, user, token: "$NAME" | "keychain:NAME", jobs: [...]}]
    "teams": None,                 # [{tenant, client_id, secret: "keychain:NAME" (only a confidential app), name, send, new_chats}]: TEAMS-1, TEAMS-6, TEAMS-13
    # new sessions: model/effort/permission_mode passed to claude (null = Claude Code settings / the model's default);
    # picker groups may override the model and the effort with their own "model"/"effort"
    "new_session": {"model": None, "effort": None, "permission_mode": None},
    "models": ["opus", "sonnet", "haiku", "fable"],          # offered in the session properties
    "efforts": ["low", "medium", "high", "xhigh", "max"],
    "permission_modes": ["manual", "acceptEdits", "plan", "auto", "dontAsk"],  # claude --permission-mode; no bypassPermissions: tasks carry text from mail and chats
    "colors": ["red", "blue", "green", "yellow", "purple", "orange", "pink", "cyan"],
    "exchange": None,              # {ews_url, auth: ntlm|basic, user, password, web_url}: Exchange for calendar and mail
    "calendar": None,              # {interval, workday: [start, end], remind_minutes, join_patterns}; null = off
    "mail": None,                  # {interval, unread_limit, my_names, rules}; null = off (rules: see mail.py)
    "questions": None,             # questions in Jira: see config.example.json ("questions"); null switches them off
    "attention": None,             # attention rules across feeds: {"rules": [...]} (see attention.py and docs/configuration.md)
    "issues": None,                # GitHub issues that involve me, through gh: {"query": ..., "interval": ...}; null: off
    "prs": None,                   # pull requests: see config.example.json ("prs"); null switches them off
    "language": None,              # interface language: null = the browser's (the languages: reference.json)
    "theme": None,                 # null = "aurora" (the themes: reference.json; "system" = light or dark as the OS)
    "auto_colors_exclude": ["red"],  # colors not picked automatically for new sessions (red reads as "waits for me")
    "radar": {"days": 7, "hide_done": False, "place": {}, "check": True, "model": "haiku", "recaps": True, "suggest": True},  # CFG-27: the board's proposals; RAD-13: the strip's length; done and seen hidden, not faded; per action: "" (on the strip) or "off"; RAD-4: the model check and its model; REC-1: the sessions' recaps
    "lists": [],                   # what to keep an eye on: [{title, match: {jira, github, slack, linear, mail, ...}, news, rules}] (lists.py)
    "handoff_model": "haiku",      # the model that writes the handoff when an issue of a session gets its own session
    "query_model": "sonnet",       # the model that writes a list's queries ("Claude writes the queries")
    "configure_model": "sonnet",   # the model of a session that sets the board up (CFG-11); "" = your default model
    "handover_days": 7,            # W-10: a closed session this old (or half full) is better handed over than resumed
    "activity_days": 90,           # ACT-13: days of history the Activity Log keeps; 0 = no journal (erased)
    "quiet_days": 3,               # M-11: a live session silent this long no longer carries its objects; 0 = never
    "autostart": True,             # the Claude Code plugin starts the board with a session when it is not running
    "login_start": False,          # CX-19: macOS: a LaunchAgent starts the board at login, with no agent
    "update_check": True,          # CFG-18: once a day, read the plugin's version on GitHub and offer the update
    "claude": {"on": True},        # AG-1 (#444): Claude's sessions on the board; the last agent on stays on
    "codex": {"on": False, "live_hours": 8, "open_in": "app", "helper_model": "",
              "new_session": {"model": None, "effort": None, "permissions": None}, "models": []},  # AG-1 (#438): a new Codex session in a terminal: -m, model_reasoning_effort, the sandbox  # CX-1: Codex's sessions on the board; a desktop thread is live this long after its last turn; CX-9: where its new sessions open
    "agent": "claude",             # CX-10: the agent new work goes to (claude, codex)
    "helper": "claude",            # CX-13: the helper of the Radar's check and the lists' queries (claude, codex)
    "text_to": {},                 # SRC-12: per source, which agents (and Claude's organization) may get its text
    "open_in": "iterm",            # where new and reopened sessions open (the places: reference.json)
    "tab_color": True,             # color the iTerm2 tab like the session (false to switch off)
    "tab_colors": {},              # optional RGB overrides: {"red": [214, 69, 47], ...}
    # context window per model id prefix; the longest matching prefix wins
    "context_window": {"default": 1000000, "claude-haiku-4-5": 200000, "claude-sonnet-4-5": 200000,
                       "claude-opus-4-5": 200000, "claude-opus-4-1": 200000, "claude-3": 200000},
}

# words that look like issue keys but are not (used when key_prefixes is empty)
NOT_KEYS = {"UTF", "ISO", "SHA", "HTTP", "HTTPS", "TLS", "SSL", "RFC", "CVE", "GMT", "UTC", "COVID", "ES", "X", "MD"}

# CFG-19: the parts that are on by default and switched off by a null in the file. A null for them in a change is kept as
# null (off); for any other key a null in a change takes the key out, back to its default
NULL_OFF = ("github",)
_cache = {"mtime": None, "cfg": None, "error": None}


_draft = threading.local()  # CFG-25: a draft config, seen by one thread while the board works out what it would show


@contextlib.contextmanager
def drafted(cfg):
    """Within it, get() in this thread is cfg (the draft as the board reads it); other threads keep the saved one."""
    was = getattr(_draft, "cfg", None)
    _draft.cfg = cfg
    try:
        yield cfg
    finally:
        _draft.cfg = was


def drafting():
    return getattr(_draft, "cfg", None) is not None


def get():
    """The merged config, re-read when the file changes (a draft instead, within drafted())."""
    d = getattr(_draft, "cfg", None)
    if d is not None:
        return d
    try:
        mtime = os.stat(PATH).st_mtime
    except FileNotFoundError:
        mtime = None
    if _cache["cfg"] is not None and _cache["mtime"] == mtime:
        return _cache["cfg"]
    cfg, err = json.loads(json.dumps(DEFAULTS)), None
    if mtime is not None:
        try:
            got = json.loads(read_text(PATH))
            if not isinstance(got, dict):
                raise ValueError("the config must be a JSON object")
            cfg.update(got)
        except Exception as e:  # a file broken by hand: say so, and keep working with the last good config (CFG-1)
            err = f"{os.path.basename(PATH)} cannot be read ({e})" + ("; the board keeps the last good settings" if _cache["cfg"] is not None else "")
            print(f"config: cannot read {PATH}: {e}", flush=True)
            if _cache["cfg"] is not None:
                cfg = _cache["cfg"]
    _cache.update(mtime=mtime, cfg=cfg, error=err)
    return cfg


def read_error():
    """Why the config file cannot be read now, or None."""
    get()
    return _cache["error"]


SOURCE_KINDS = ("jira", "bitbucket", "github", "teamcity", "gitlab", "gitea", "jenkins", "gmail", "exchange", "ical", "slack", "linear", "teams")


def sources(kind, cfg=None):
    """The switched-on instances of a source: its config value may be one object, a list of them or null; an
    instance with "enabled": false is kept in the file but off."""
    v = (cfg or get()).get(kind)
    items = v if isinstance(v, list) else [v] if isinstance(v, dict) else []
    return [x for x in items if isinstance(x, dict) and x.get("enabled", True) is not False]


def source(kind, cfg=None):
    """The first switched-on instance of a source, or None (for sources the board uses one instance of)."""
    return (sources(kind, cfg) or [None])[0]


def instance_id(kind, inst):
    """What an instance of a source is called, with no secret in it: a Gmail's address, an iCal's name (or a mark of its
    address), else the host of its URL or its name."""
    if kind == "gmail":
        return (inst.get("user") or "").strip().lower() or kind
    if kind == "ical":
        return inst.get("name") or "ical:" + hashlib.sha1((inst.get("url") or "").encode()).hexdigest()[:8]
    return inst_id({"url": inst.get("url") or inst.get("ews_url")}) or inst.get("name") or kind


def instances(kind, named=None):
    """[(its id, the instance)] of a source's switched-on instances; named: only those of that id, URL, user or name."""
    out: list = []
    for x in sources(kind):
        i, n = instance_id(kind, x), 2
        while any(i == o for o, _ in out):  # two at one host
            i, n = f"{instance_id(kind, x)}#{n}", n + 1
        out.append((i, x))
    if not named:
        return out
    low = lambda v: str(v or "").strip().rstrip("/").lower()
    return [(i, x) for i, x in out if low(i) == low(named)] or \
        [(i, x) for i, x in out if low(named) in [low(x.get(k)) for k in ("url", "ews_url", "user", "name") if x.get(k)]]


class Unreadable(ValueError):
    """The config file cannot be read (broken by hand): nothing can be changed through the board until it is fixed."""


class Unread(dict):
    """ARCH-22 (#804): what a file of the board's that could not be read gives: empty to look at, never written back
    (save_json refuses it), so a read that failed never becomes a file with nothing in it."""


class StoreUnreadable(OSError):
    """ARCH-22: a write over a file that could not be read: refused, the file keeps what it holds."""


def load_json(path):
    """ARCH-22 (#804): a JSON object the board keeps in a file. Not there: {} (a first start). Not JSON or not an object
    (broken by hand, or by a disk): set aside as <file>.broken, kept for the user, and {}. Cannot be read (a passing
    error: permissions, a disk, a lock): Unread, which no save writes."""
    try:
        text = read_text(path)
    except FileNotFoundError:
        return {}
    except OSError as e:
        print(time.strftime("%H:%M:%S"), f"{os.path.basename(path)} cannot be read now ({e}): nothing is written over it",
              file=sys.stderr, flush=True)
        return Unread()
    try:
        d = json.loads(text)
        if isinstance(d, dict):
            return d
        raise ValueError(f"its root is a JSON {type(d).__name__}, not an object")
    except ValueError as e:
        try:
            os.replace(path, path + ".broken")
        except OSError:
            return Unread()
        print(time.strftime("%H:%M:%S"), f"{os.path.basename(path)} was broken ({e}): kept as {os.path.basename(path)}.broken",
              file=sys.stderr, flush=True)
        return {}


def save_json(path, data, **dump):
    """ARCH-22 (#804): write a JSON file of the board's at once (a temporary file, then a rename); never what a failed
    read gave (Unread): StoreUnreadable, the file keeps what it holds."""
    if isinstance(data, Unread):
        raise StoreUnreadable(f"{os.path.basename(path)} could not be read: not written over")
    tmp = path + ".tmp"
    with private_open(tmp) as f:
        json.dump(data, f, **dump)
    os.replace(tmp, path)


def user_config():
    """The config file as written by the user (no defaults merged in). CFG (#804): a root that is not an object is
    unreadable, never an empty config a save would write over it."""
    try:
        d = json.loads(read_text(PATH))
        if not isinstance(d, dict):
            raise ValueError(f"its root is a JSON {type(d).__name__}, not an object")
        return d
    except FileNotFoundError:
        return {}
    except ValueError as e:
        raise Unreadable(f"{os.path.basename(PATH)} cannot be read ({e}): fix it by hand; the version before the last "
                         f"save is {os.path.basename(PATH)}.bak next to it") from None


def read_text(path):
    """A file the board wrote: UTF-8; one written before the board said so (Windows: the locale's code page) still reads."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        import locale
        return raw.decode(locale.getpreferredencoding(False), errors="replace")


def save_user_config(cfg):
    """Write the config atomically, keeping the previous version as config.json.bak."""
    if not isinstance(cfg, dict):
        raise ValueError("config must be a JSON object")
    data = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    if os.path.exists(PATH):
        old = read_text(PATH)
        with private_open(PATH + ".bak.tmp", encoding="utf-8") as b:  # SEC-7: a copy of what may hold passwords
            b.write(old)
        os.replace(PATH + ".bak.tmp", PATH + ".bak")
    tmp = PATH + ".tmp"
    with private_open(tmp, encoding="utf-8") as f:  # it may hold passwords
        f.write(data)
    os.replace(tmp, PATH)
    _cache.update(mtime=None, cfg=None)


def _host_re(url):
    return re.escape(re.sub(r"^https?://", "", (url or "").rstrip("/")))


def pr_re():
    parts = [r"https://github\.com/[^/\s]+/[^/\s]+/pull/\d+"]
    for gl in sources("gitlab"):  # a merge request: <server>/<group/project>/-/merge_requests/<iid>
        parts.append(rf"https?://{_host_re(gl.get('url') or 'https://gitlab.com')}/(?:[^\s/]+/)+-/merge_requests/\d+")
    for gt in sources("gitea"):  # a pull request: <server>/<owner>/<repo>/pulls/<index>
        if gt.get("url"):
            parts.append(rf"https?://{_host_re(gt['url'])}/[^\s/]+/[^\s/]+/pulls/\d+")
    bb = source("bitbucket")
    if bb and bb.get("url"):
        parts.insert(0, rf"https?://{_host_re(bb['url'])}/projects/[^/\s]+/repos/[^/\s]+/pull-requests/\d+")
    return re.compile("|".join(parts))


def tc_re():
    """Build links of any configured TeamCity server."""
    hosts = [_host_re(tc["url"]) for tc in sources("teamcity") if tc.get("url")]
    if not hosts:
        return None
    return re.compile(rf"https?://(?:{'|'.join(hosts)})/(?:buildConfiguration/[\w.-]+/\d+"
                      r"|viewLog\.html\?buildId=\d+(?:&buildTypeId=[\w.-]+)?|build/\d+)")


# ---- Jira instances --------------------------------------------------------

def inst_id(inst):
    """How other settings refer to a Jira instance: its host (an explicit "name" still works)."""
    return re.sub(r"^https?://", "", (inst.get("url") or "").rstrip("/")).split("/")[0]


def jira_named(ref):
    """An instance by its host, URL or legacy name."""
    for j in sources("jira"):
        if ref in (j.get("name"), inst_id(j), j.get("url"), (j.get("url") or "").rstrip("/")):
            return j
    from .i18n import UserError
    raise UserError("no_jira_named", name=ref, path=PATH)


KEYCHAIN_TTL = 300  # seconds a value read from the OS keychain is kept, so requests do not each run a lookup
_keychain: dict = {}  # service -> (time read, value)


def keychain(service):
    """A password stored under the service name: the login keychain on macOS (security), the Secret Service on
    Linux (secret-tool, attribute "service"). "" when there is none or no such tool. Only a found value is kept: a
    missing entry is looked up again next time, so one stored meanwhile counts at once."""
    hit = _keychain.get(service)
    if hit and time.time() - hit[0] < KEYCHAIN_TTL:
        return hit[1]
    if sys.platform == "darwin":
        cmd = ["security", "find-generic-password", "-s", service, "-w"]
    elif shutil.which("secret-tool"):
        cmd = ["secret-tool", "lookup", "service", service]
    else:
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        value = r.stdout.rstrip("\n") if r.returncode == 0 else ""
    except Exception:
        value = ""
    if value:
        _keychain[service] = (time.time(), value)
    return value


def keychain_set(service, value):
    """TEAMS-3: store a value the board itself got (a sign-in's refresh token) under the service name; "" value
    deletes it. The value goes on stdin, never in a command's arguments (another program could read those). True when
    stored. Only macOS (security) and Linux (secret-tool); elsewhere nothing is kept, and the user signs in again."""
    _keychain.pop(service, None)
    try:
        if sys.platform == "darwin":
            if not value:
                subprocess.run(["security", "delete-generic-password", "-s", service], capture_output=True, timeout=10)
                return True
            q = lambda x: '"' + x.replace("\\", "\\\\").replace('"', '\\"') + '"'
            line = f"add-generic-password -U -a mycenter -s {q(service)} -w {q(value)}\n"
            r = subprocess.run(["security", "-i"], input=line, capture_output=True, text=True, timeout=10)
        elif shutil.which("secret-tool"):
            if not value:
                subprocess.run(["secret-tool", "clear", "service", service], capture_output=True, timeout=10)
                return True
            r = subprocess.run(["secret-tool", "store", "--label", service, "service", service], input=value,
                               capture_output=True, text=True, timeout=10)
        else:
            return False
    except Exception:
        return False
    if r.returncode == 0 and value:
        _keychain[service] = (time.time(), value)
    return r.returncode == 0


def is_ref(ref):
    """The value points elsewhere ($NAME, keychain:NAME) rather than being the secret itself."""
    ref = ref or ""
    return (ref.startswith("$") and not ref.startswith("$$")) or ref.startswith("keychain:")


def secret(ref):
    """A config value that may point elsewhere: "$NAME" or "${NAME}" is the server's environment variable,
    "keychain:NAME" the password stored under that service name in the OS keychain, "$$..." a literal "$...";
    anything else is the value itself."""
    ref = ref or ""
    if ref.startswith("$$"):
        return ref[1:]
    if ref.startswith("keychain:"):
        return keychain(ref[len("keychain:"):].strip())
    m = re.fullmatch(r"\$\{?(\w+)\}?", ref.strip())
    return os.environ.get(m[1], "") if m else ref


def cred_refs(block):
    """("user", "password") as written in a Jira/Bitbucket/Exchange block; the older user_env/pass_env
    (bare variable names) are read as "$NAME"."""
    def one(key, old):
        if block.get(key):
            return block[key]
        return "$" + block[old] if block.get(old) else ""
    return one("user", "user_env"), one("password", "pass_env")


def creds(block, required=True):
    """(login, password) of a Jira/Bitbucket/Exchange block."""
    ru, rp = cred_refs(block)
    u, p = secret(ru), secret(rp)
    if required and (not u or not p):
        from .i18n import UserError
        raise UserError("no_creds", user=ru or "—", password=rp if is_ref(rp) else ("***" if rp else "—"))
    return u, p


def auth_header(inst):
    """How a Jira or Bitbucket block signs in: with its "token" (a personal or HTTP access token, as a reference) as
    Bearer, which Bitbucket 10+ requires (it ships with Basic authentication off, #226) and Jira Data Center takes;
    else with its user and password (Basic)."""
    if inst.get("token"):
        token = secret(inst["token"])
        if not token:
            from .i18n import UserError
            raise UserError("no_creds", user="—", password=inst["token"] if is_ref(inst["token"]) else "***")
        return {"Authorization": "Bearer " + token}
    u, p = creds(inst)
    return {"Authorization": "Basic " + base64.b64encode(f"{u}:{p}".encode()).decode()}


def public():
    """What the page needs to build links."""
    c = get()
    return {"issue_bases": [{"prefixes": j.get("prefixes") or [], "url": j["url"].rstrip("/")} for j in sources("jira", c)],
            "jira_ids": [inst_id(j) for j in sources("jira", c)],
            "picker": bool(c["picker"]), "config_path": PATH, "models": c["models"], "efforts": c["efforts"], "permission_modes": c["permission_modes"], "open_in": c.get("open_in") or "iterm",
            "agent": c.get("agent") or "claude", "helper": c.get("helper") or "claude",
            "colors": c["colors"], "context_window": c["context_window"], "language": c.get("language"), "theme": c.get("theme"),
            # nothing connected yet but GitHub through gh: the page offers a first setup with Claude
            "unconfigured": not any(sources(k, c) for k in SOURCE_KINDS if k != "github")}


def err_text(e):
    """A short text for a polling error; network failures read as "unreachable" instead of urlopen noise."""
    txt = str(getattr(e, "reason", None) or e)
    if re.search(r"nodename nor servname|Name or service not known|getaddrinfo|timed out|Connection refused|"
                 r"Network is unreachable|No route to host|Could not resolve host|curl (6|7|28)$", txt, re.I):
        return "unreachable (network or VPN?)"
    return txt[:200]
