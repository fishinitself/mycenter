"""TEAMS-2: signing in to Microsoft Teams. "Sign in" opens the browser at Microsoft's sign-in page; the board waits on
a loopback port of its own (http://localhost:<port>, a one-time listener, not the board's server) for the code, checks
the state it sent, swaps the code for tokens with the PKCE verifier, and keeps the refresh token in the keychain
(TEAMS-3). The code and the tokens are never logged, never in the board's state or config."""
import http.server, secrets, threading, time, urllib.parse

from ..services import connections
from ..services.kinds.teams import AADSTS

WAIT = 300  # seconds the listener waits for the browser
_flows: dict = {}  # the store name -> {"state": "waiting" | "done" | "failed", "error", "at"}
_lock = threading.Lock()

PAGE = """<!DOCTYPE html><meta charset="utf-8"><title>MY CENTER</title>
<body style="font:16px system-ui;margin:3em;color:#ddd;background:#111"><p>{}</p></body>"""


def start(conf):
    """Begin a sign-in: {"url": the page to open}. One at a time per tenant and app: a new one replaces the old."""
    for k in ("tenant", "client_id"):
        if not (conf.get(k) or "").strip():
            raise ValueError(f"no {k}")
    t = connections.teams
    t.gate()  # TEAMS-7: off, no listener and no sign-in page
    name, state = t.store(conf), secrets.token_urlsafe(24)
    verifier, challenge = t.pkce()
    done = threading.Event()
    srv_box: dict = {}

    class Back(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):  # the request line holds the code: never logged
            pass

        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if q.get("state", [""])[0] != state:  # not our answer (a favicon, another tab): nothing happens
                self.send_response(404)
                self.end_headers()
                return
            if "error" in q:
                desc = (q.get("error_description") or q["error"])[0].split("\r")[0].split("\n")[0]
                code = next((c for c in AADSTS if f"AADSTS{c}:" in desc), None)
                _set(name, "failed", AADSTS.get(code or "") or desc[:200])
            else:
                try:
                    t.redeem(conf, q.get("code", [""])[0], srv_box["redirect"], verifier)
                    _set(name, "done")
                except Exception as e:  # noqa: BLE001  said on the page and in Settings
                    _set(name, "failed", str(e)[:300])
            f = _flows.get(name) or {}
            text = "Signed in to Teams. You can close this tab." if f.get("state") == "done" else "The sign-in failed: " + f.get("error", "")
            body = PAGE.format(text.replace("&", "&amp;").replace("<", "&lt;")).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

    srv = http.server.HTTPServer(("127.0.0.1", 0), Back)
    srv.timeout = 1
    redirect = f"http://localhost:{srv.server_address[1]}"  # TEAMS-2: as registered, with the port of the moment
    srv_box["redirect"] = redirect
    with _lock:
        old = _flows.get(name)
        if old and old.get("stop"):
            old["stop"].set()
        stop = threading.Event()
        _flows[name] = {"state": "waiting", "error": "", "at": time.time(), "stop": stop}

    def serve():
        end = time.time() + WAIT
        try:
            while not done.is_set() and not stop.is_set() and time.time() < end:
                srv.handle_request()
            if not done.is_set() and not stop.is_set():
                _set(name, "failed", "no answer from the browser in 5 minutes: sign in again")
        finally:
            srv.server_close()

    threading.Thread(target=serve, daemon=True).start()
    return {"url": t.authorize_url(conf, redirect, state, challenge)}


def _set(name, state, error=""):
    with _lock:
        f = _flows.setdefault(name, {})
        f.update(state=state, error=error, at=time.time())


def status(conf, lang="en"):
    """{"state": "none" | "waiting" | "done" | "failed", "error", "signed_in"}; off (TEAMS-7), the error says why, and
    Sign out still works."""
    t = connections.teams
    f = _flows.get(t.store(conf)) or {}
    off = t.off()
    err = off.render(lang) if off else f.get("error") or ""  # off is the truth of now, over an older failure
    return {"state": f.get("state") or "none", "error": err, "signed_in": t.signed_in(conf)}


def sign_out(conf):
    connections.teams.sign_out(conf)
    _flows.pop(connections.teams.store(conf), None)
    return {"ok": True}
