"""Codex's app-server and its headless runs: the helper model and the sessions' transport for Codex (CX-2)."""
import base64, json, os, queue, shutil, socket, struct, subprocess, tempfile, threading, time
from mycenter.settings import config


class CodexError(Exception):
    pass


class _CodexWs:
    """JSON-RPC over the WebSocket of Codex's app-server daemon, on its unix socket (CX-2)."""

    def __init__(self, path, timeout):
        self.s = socket.socket(getattr(socket, "AF_UNIX"))
        self.s.settimeout(timeout)
        self.s.connect(path)
        nonce = base64.b64encode(os.urandom(16))  # RFC 6455: a fresh key per connection
        self.s.sendall(b"GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       b"Sec-WebSocket-Key: " + nonce + b"\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            got = self.s.recv(4096)
            if not got:
                raise CodexError("closed")
            self.buf += got
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise CodexError("no websocket")

    def send(self, obj):
        data, mask = json.dumps(obj).encode(), os.urandom(4)
        n = len(data)
        size = bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.s.sendall(bytes([0x81]) + size + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _need(self, k):
        while len(self.buf) < k:
            got = self.s.recv(65536)
            if not got:
                raise CodexError("closed")
            self.buf += got

    def recv(self):
        """The next text message as an object; control frames are skipped (a ping gets its pong)."""
        while True:
            self._need(2)
            op, n, i = self.buf[0] & 15, self.buf[1] & 127, 2
            if n == 126:
                self._need(4)
                n, i = struct.unpack(">H", self.buf[2:4])[0], 4
            elif n == 127:
                self._need(10)
                n, i = struct.unpack(">Q", self.buf[2:10])[0], 10
            self._need(i + n)
            data, self.buf = self.buf[i:i + n], self.buf[i + n:]
            if op == 8:
                raise CodexError("closed")
            if op == 9:
                self.s.sendall(bytes([0x8A, 0x80 | len(data)]) + b"\0\0\0\0" + data)
            elif op == 1:
                return json.loads(data)

    def close(self):
        try:
            self.s.close()
        except OSError:
            pass


class _CodexChild:
    """A `codex app-server` the board runs itself, on stdio: the threads, without live statuses (CX-2)."""

    def __init__(self, exe, timeout):
        self.timeout, self.q = timeout, queue.Queue()
        self.p = subprocess.Popen([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, cwd=tempfile.gettempdir())
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.p.stdout or []:
            try:
                self.q.put(json.loads(line))
            except ValueError:
                continue
        self.q.put(None)

    def send(self, obj):
        if self.p.poll() is not None or not self.p.stdin:
            raise CodexError("gone")
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def recv(self):
        try:
            m = self.q.get(timeout=self.timeout)
        except queue.Empty:
            raise CodexError("timeout")
        if m is None:
            raise CodexError("gone")
        return m

    def close(self):
        try:
            self.p.terminate()
            self.p.wait(timeout=5)  # reaped: no process left behind
        except (OSError, subprocess.TimeoutExpired):
            pass


RETRY = (10, 30, 60, 300)  # CX-2a (#688): seconds before the daemon's socket that did not answer is tried again


class CodexServer:
    """Codex's app-server (#247, CX-2): the threads of its desktop app and command line. The daemon the command line
    starts gives live statuses (working, waits for approval or an answer); the board only connects to it, never starts
    it. Without it, one `codex app-server` child of the board's own answers from the same store, with no live status.
    It reads (thread/list) and, on the user's click, names a thread (thread/name/set, CX-21); the board's client name
    marks it (CX-3)."""
    NAME = "mycenter-board"

    def __init__(self):
        self.lock, self.conn, self.live, self.n = threading.Lock(), None, False, 0
        # CX-2a (#688): a socket that did not answer: (its identity, when to try it again, how many times it failed);
        # a changed socket is tried at once, the same one again after RETRY (a timeout passes, a crashed daemon's not)
        self.bad = None

    def _sock(self):
        """The daemon's socket when there is one worth trying: (path, its identity)."""
        try:
            st = os.stat(self.socket_path())
        except OSError:
            return None
        ident = (st.st_ino, st.st_mtime)
        if not hasattr(socket, "AF_UNIX") or (self.bad and self.bad[0] == ident and time.time() < self.bad[1]):
            return None
        return ident

    def home(self):
        return os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")

    def exe(self):
        return os.environ.get("MYCENTER_CODEX_CLI") or shutil.which("codex")

    def socket_path(self):
        return os.path.join(self.home(), "app-server-control", "app-server-control.sock")

    def _open(self, timeout):
        """The daemon when it runs, else the board's own child; initialized. CX-2a (#703): connecting to the daemon and
        its answer to initialize are one try: a daemon that takes the connection and stalls is backed off as one that
        did not answer, closed, and the child answers meanwhile."""
        ident = self._sock()
        if ident:
            try:
                self.conn, self.live = _CodexWs(self.socket_path(), timeout), True
                self._init()
                self.bad = None
                return
            except (OSError, CodexError, ValueError, AttributeError, TypeError, KeyError):  # #705: a garbled answer too
                if self.conn:
                    self.conn.close()
                n = self.bad[2] + 1 if self.bad and self.bad[0] == ident else 0
                self.conn, self.live, self.bad = None, False, (ident, time.time() + RETRY[min(n, len(RETRY) - 1)], n)
        exe = self.exe()
        if not exe:
            raise CodexError("missing")
        self.conn, self.live = _CodexChild(exe, timeout), False
        self._init()

    def _init(self):
        assert self.conn is not None
        self._rpc("initialize", {"clientInfo": {"name": self.NAME, "version": "1"}}, strict=True)
        self.conn.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})

    def _rpc(self, method, params, strict=False):
        assert self.conn is not None
        self.n += 1
        self.conn.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params})
        while True:
            m = self.conn.recv()
            if m.get("id") == self.n and "method" not in m:
                if "error" in m:
                    raise CodexError(str((m["error"] or {}).get("message") or m["error"]))
                if strict and not isinstance(m.get("result"), dict):  # ASG-14: initialize answers with an object
                    raise CodexError("bad answer")
                return m.get("result") or {}

    def call(self, method, params=None, timeout=10):
        """One request; a broken connection is opened again once (the daemon may have come or gone)."""
        with self.lock:
            for attempt in (0, 1):
                try:
                    if self.conn is None or (not self.live and self._sock()):
                        if self.conn:
                            self.conn.close()
                        self._open(timeout)
                    return self._rpc(method, params or {})
                except (OSError, CodexError, ValueError) as x:
                    if self.conn:
                        self.conn.close()
                    self.conn = None
                    if attempt or str(x) == "missing":
                        raise CodexError(str(x)) from x
            return {}

    complete = True  # #851: the last threads() read every thread updated since its time (not cut at `most`)

    def threads(self, since, page=50, most=200):
        """Threads updated since `since` (epoch seconds), the newest first; with live statuses when from the daemon.
        #851: at most `most` (a poll's budget); `complete` says whether more were left unread."""
        out, cursor, self.complete = [], None, True
        while True:
            if len(out) >= most:
                self.complete = False  # more may follow: who is missing is not known to be gone
                break
            r = self.call("thread/list", {"limit": page, "sortKey": "updated_at", **({"cursor": cursor} if cursor else {})})
            data = r.get("data") or []
            out += [t for t in data if (t.get("updatedAt") or 0) >= since]
            cursor = r.get("nextCursor")
            if not cursor or not data or (data[-1].get("updatedAt") or 0) < since:
                break
        return out

    def close(self):
        with self.lock:
            if self.conn:
                self.conn.close()
            self.conn = None

    def queue(self, sid, text, timeout=30):
        """CX-8: a text for a thread, through Codex's own queue (`codex queue`): whoever holds the thread (its desktop
        app, the command line's daemon) runs it when the thread is free. CodexError when it is not taken."""
        exe = self.exe()
        if not exe:
            raise CodexError("missing")
        r = subprocess.run([exe, "queue", "--thread", sid, "--message", text], capture_output=True, text=True, timeout=timeout,
                           cwd=tempfile.gettempdir())
        if r.returncode:
            raise CodexError((r.stderr or r.stdout or "").strip().splitlines()[-1:][0] if (r.stderr or r.stdout).strip() else "queue failed")


class CodexCLI:
    """CX-13: Codex run once for a short job (codex exec): a recap of a Codex session, the Radar's check, a list's
    queries when the helper setting names Codex. Like ClaudeCLI (SEC-2, SEC-16): nothing kept (--ephemeral: no thread
    in the user's list), none of the user's config, rules, MCP servers, plugins or skills, no web search, in an empty
    folder. Its tools are switched off; those Codex keeps (code mode's exec, spawning an agent) fail closed: a prompt
    that tries a command gets an error and no file (checked with a mail that asked for `ls ~`). The prompt goes on
    stdin (SEC-5)."""
    name = "codex"
    OFF = ("shell_tool", "unified_exec", "code_mode_host", "view_image", "image_generation", "multi_agent", "browser_use",
           "computer_use", "plugins", "apps", "goals", "sleep_tool")

    def __init__(self, server):
        self.server = server  # the app-server's connection: it knows which codex runs (exe)

    def env(self):
        """The board may run under a Codex session: the run must not take its thread for its own."""
        return {k: v for k, v in os.environ.items() if not k.startswith("CODEX_") or k == "CODEX_HOME"}

    def args(self, model, cwd):
        exe = self.server.exe()
        if not exe:
            raise FileNotFoundError("codex")
        out = [exe, "exec", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "-s", "read-only",
               "-c", 'approval_policy="never"', "-c", 'web_search="disabled"', "-c", 'model_reasoning_effort="low"',
               "-c", "skills.include_instructions=false", "-c", "tools.update_plan.enabled=false"]  # not the user's skills either
        for f in self.OFF:
            out += ["--disable", f]
        return out + (["-m", model] if model else []) + ["--json", "-C", cwd, "-"]

    def ask(self, text, model, timeout, fork_of=None, own_settings=False, cwd=None, purpose=None):
        """-> (the answer, 0.0: Codex's plan has no price per call). The model is codex.helper_model ("" = Codex's
        default), not the Claude name the caller passes. fork_of is not offered: a fork would write to the user's thread."""
        if fork_of:
            raise RuntimeError("Codex cannot write a hand-off: it would write to the session's own thread")
        want = (config.get().get("codex") or {}).get("helper_model") or ""
        with tempfile.TemporaryDirectory(prefix="mycenter-codex-") as d:
            p = subprocess.Popen(self.args(want, d), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=d,
                                 env=self.env(), text=True, start_new_session=os.name != "nt")
            try:
                out, err = p.communicate(text, timeout=timeout)
            except subprocess.TimeoutExpired:  # the whole group: nothing of the run is left behind
                if os.name != "nt":
                    try:
                        os.killpg(p.pid, 9)
                    except OSError:
                        pass
                p.kill()
                p.communicate()
                raise
            r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
        answer, used, why = "", None, ""
        for line in (r.stdout or "").splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            it = ev.get("item") or {}
            if ev.get("type") == "item.completed" and it.get("type") == "agent_message" and it.get("phase") != "commentary":
                answer = (it.get("text") or "").strip() or answer
            elif ev.get("type") == "turn.completed":
                used = ev.get("usage") or {}
            elif ev.get("type") in ("turn.failed", "error"):
                why = str((ev.get("error") or {}).get("message") or ev.get("message") or why)
        if used is not None:  # CFG-16: tokens, no cost
            try:
                from mycenter.services import usage
                usage.record(purpose, {"modelUsage": {want or "codex": {}}, "usage": {
                    "input_tokens": int(used.get("input_tokens") or 0) - int(used.get("cached_input_tokens") or 0),
                    "output_tokens": int(used.get("output_tokens") or 0), "cache_read_input_tokens": int(used.get("cached_input_tokens") or 0)}})
            except OSError:
                pass
        if r.returncode or not answer:
            msg = why or (r.stderr or "").strip()
            raise RuntimeError(msg.splitlines()[-1][:300] if msg else "no answer")
        return answer, 0.0
