"""The Teams connection (ARCH-4, SRC-1): the one way to that service."""
import base64, html, json, os, re, threading, time, urllib.error, urllib.parse, urllib.request
from mycenter.settings import config, i18n
from .base import Connection


class TeamsError(RuntimeError):
    """A sign-in or Graph error, in plain words (TEAMS-4); code: Microsoft's AADSTS number, if any."""
    def __init__(self, text, code=None):
        super().__init__(text)
        self.code = code


# TEAMS-4: Microsoft's sign-in errors the user can act on, in plain words
AADSTS = {
    "700025": "the app is registered as a public client: no secret is needed (the board retries without it)",
    "7000218": "the app is registered as a confidential (web) client: it needs its client secret (a keychain: reference)",
    "7000215": "the client secret is wrong or expired: ask for a new one and store it in the Keychain again",
    "50011": "the redirect URI does not match: the app needs the platform 'Mobile and desktop applications' with http://localhost",
    "53000": "Conditional Access wants a compliant device: sign in from Safari or Edge, or Chrome with Microsoft's Single Sign-On extension",
    "53003": "Conditional Access blocked the sign-in: ask the admin which condition it needs",
    "65001": "the permissions are not consented yet: the admin grants consent for them (with Replies on, sending may be the one missing: turn Replies off to read without it)",
    "50105": "the app is assigned to other users only: the admin assigns it to you",
    "90002": "no such tenant: check the tenant id",
    "700016": "no such app in this tenant: check the application (client) id and the tenant id",
    "70008": "the sign-in expired: sign in again",
    "700082": "the sign-in expired: sign in again",
    "50173": "the sign-in expired after a password change: sign in again",
}


class Teams(Connection):
    """Microsoft Teams through Microsoft Graph, as the signed-in user (delegated permissions only), by the authorization
    code flow with PKCE (TEAMS-2). The refresh token is kept only in the OS keychain (TEAMS-3); the access token only in
    memory."""
    kind = "teams"
    SCOPES = ["openid", "offline_access", "User.Read", "Chat.Read", "Team.ReadBasic.All", "Channel.ReadBasic.All",
              "ChannelMessage.Read.All"]  # reading: the feed's token never asks for more (TEAMS-6, #503)
    SEND = ["ChatMessage.Send", "ChannelMessage.Send"]  # asked at sign-in only with Replies on (`send`), for a reply's own token
    NEW = ["Chat.Create", "User.ReadBasic.All"]  # TEAMS-13 (#509): with New chats on (`new_chats`): find a person, start a chat

    @classmethod
    def sending(cls, conf):
        """The permissions the send token is asked with: none with Replies and New chats off."""
        return (cls.SEND if conf.get("send") or conf.get("new_chats") else []) + (cls.NEW if conf.get("new_chats") else [])

    @classmethod
    def scopes(cls, conf):
        """What the sign-in asks for: reading, and sending too with Replies or New chats on (TEAMS-6, TEAMS-13)."""
        return cls.SCOPES + cls.sending(conf)

    def __init__(self):
        self._access: dict = {}  # store name -> (access token, expires at)
        self._signins: dict = {}  # store name -> how many sign-ins and sign-outs so far (TEAMS-3a)
        # TEAMS-3a (#758): a sign-in's change, and keeping a token, happen whole under this lock: what a call read (the
        # sign-in, its refresh token) is checked again under it before anything is kept; the network stays outside
        self._lock = threading.RLock()

    @staticmethod
    def login():
        return (os.environ.get("MYCENTER_TEAMS_LOGIN") or "https://login.microsoftonline.com").rstrip("/")

    @staticmethod
    def graph():
        return (os.environ.get("MYCENTER_TEAMS_API") or "https://graph.microsoft.com/v1.0").rstrip("/")  # DEMO-10, tests

    @staticmethod
    def store(conf):
        """The keychain entry of this sign-in: one per tenant and app."""
        ids = re.sub(r"[^\w.-]", "", f"{conf.get('tenant', '')}.{conf.get('client_id', '')}")
        return "mycenter.teams.refresh." + ids

    @staticmethod
    def pkce():
        """(verifier, challenge): S256."""
        import hashlib, secrets
        verifier = secrets.token_urlsafe(64)[:96]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        return verifier, challenge

    def authorize_url(self, conf, redirect, state, challenge):
        q = {"client_id": conf["client_id"], "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
             "scope": " ".join(self.scopes(conf)), "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "prompt": "select_account"}
        return f"{self.login()}/{urllib.parse.quote(conf['tenant'])}/oauth2/v2.0/authorize?" + urllib.parse.urlencode(q)

    @staticmethod
    def off():
        """TEAMS-7: why the whole source is off now (a UserError to raise or say), or None."""
        from mycenter.settings import textrules
        why = textrules.source_off("teams")
        return i18n.UserError(why[0], **why[1]) if why else None

    def gate(self):
        """TEAMS-7: off, nothing is asked of Microsoft and a token from before is not used."""
        e = self.off()
        if e:
            self._access.clear()
            raise e

    def _token(self, conf, form):
        """POST to the token endpoint; a confidential app's secret goes with it, and a public app's refusal of a secret
        retries without it (TEAMS-2: the board does not have to know which way the app was registered)."""
        secret = config.secret(conf.get("secret")) if conf.get("secret") else ""
        try:
            return self._post_token(conf, {**form, **({"client_secret": secret} if secret else {})})
        except TeamsError as e:
            if secret and e.code == "700025":
                return self._post_token(conf, form)
            raise

    def _post_token(self, conf, form):
        url = f"{self.login()}/{urllib.parse.quote(conf['tenant'])}/oauth2/v2.0/token"
        req = urllib.request.Request(url, data=urllib.parse.urlencode({"client_id": conf["client_id"], **form}).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read().decode("utf-8", "replace") or "{}")
            except ValueError:
                err = {}
            codes = [str(c) for c in err.get("error_codes") or []]
            code = codes[0] if codes else None
            raise TeamsError(AADSTS.get(code or "") or (err.get("error_description") or err.get("error") or f"HTTP {e.code}").splitlines()[0][:200],
                             code) from None

    def signin(self, conf):
        """Which sign-in the tokens in memory and the keychain belong to: a new sign-in or a sign-out makes another."""
        return self._signins.get(self.store(conf), 0)

    def _new_signin(self, conf):
        """TEAMS-3a (#752): a sign-in or a sign-out ends the one before: none of its tokens is used again, the send token
        included, and a refresh still on its way for it keeps nothing. Called under the lock."""
        self._signins[self.store(conf)] = self.signin(conf) + 1
        self._access.pop(self.store(conf), None)
        self._access.pop(self.store(conf) + ":send", None)

    def _snapshot(self, conf):
        """(the sign-in, its refresh token), read together."""
        with self._lock:
            return self.signin(conf), config.keychain(self.store(conf))

    def _keep(self, conf, tok, signin, key=None):
        """Keeps a refresh's answer for the sign-in it was asked for: a rotated refresh token in the keychain first, then
        the access token in memory. False, and nothing kept, when that sign-in has ended meanwhile (TEAMS-3a)."""
        if not tok.get("access_token"):
            raise TeamsError("the sign-in gave no access token")
        with self._lock:
            if signin != self.signin(conf):
                return False
            if tok.get("refresh_token") and not config.keychain_set(self.store(conf), tok["refresh_token"]):
                raise TeamsError("the keychain did not take the sign-in (TEAMS-3: it is kept nowhere else)")
            self._access[key or self.store(conf)] = (tok["access_token"], time.time() + int(tok.get("expires_in") or 3600) - 120)
            return True

    def redeem(self, conf, code, redirect, verifier):
        """The sign-in's code for tokens: kept (TEAMS-3). The account may have changed since the sign-in began.
        TEAMS-3a (#758): the new sign-in starts only once its refresh token is in the keychain; till then, and if that
        fails, the one before stays whole (no half of each)."""
        self.gate()
        tok = self._token(conf, {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect,
                                 "code_verifier": verifier, "scope": " ".join(self.scopes(conf))})
        if not tok.get("access_token") or not tok.get("refresh_token"):
            raise TeamsError("the sign-in gave no " + ("access" if not tok.get("access_token") else "refresh") + " token: sign in again")
        with self._lock:
            if not config.keychain_set(self.store(conf), tok["refresh_token"]):
                raise TeamsError("the keychain did not take the sign-in (TEAMS-3: it is kept nowhere else)")
            self._new_signin(conf)
            self._access[self.store(conf)] = (tok["access_token"], time.time() + int(tok.get("expires_in") or 3600) - 120)

    def signed_in(self, conf):
        return bool(config.keychain(self.store(conf)))

    def sign_out(self, conf, signin=None):
        """Ends the sign-in; with `signin`, only if that is still the one (a refresh refused for good)."""
        with self._lock:
            if signin is not None and signin != self.signin(conf):
                return
            self._new_signin(conf)
            config.keychain_set(self.store(conf), "")

    def access(self, conf):
        """A valid access token: the one in memory, or a new one from the kept refresh token; every Graph call asks here,
        so TEAMS-7 is checked first."""
        self.gate()
        kept = self._access.get(self.store(conf))
        if kept and time.time() < kept[1]:
            return kept[0]
        signin, refresh = self._snapshot(conf)
        if not refresh:
            raise TeamsError("not signed in: Settings → Sources → Teams → Sign in")
        try:
            tok = self._token(conf, {"grant_type": "refresh_token", "refresh_token": refresh, "scope": " ".join(self.SCOPES)})
        except TeamsError as e:
            if e.code in ("70008", "700082", "50173", "invalid_grant"):
                self.sign_out(conf, signin)  # it can't come back: the user signs in again
            raise
        if not self._keep(conf, tok, signin):
            return self.access(conf)  # TEAMS-3a: the sign-in changed meanwhile: the new one's token
        return tok["access_token"]

    def access_send(self, conf):
        """A token to send with (TEAMS-6, #503): its own, from the same refresh token with the send permissions, so
        reading never needs them. Refused, it says what to do and the read sign-in stays."""
        self.gate()
        if not self.sending(conf):
            raise TeamsError("replies are off: Settings → Sources → Teams → Replies, then sign in again")
        key = self.store(conf) + ":send"
        kept = self._access.get(key)
        if kept and time.time() < kept[1]:
            return kept[0]
        signin, refresh = self._snapshot(conf)
        if not refresh:
            raise TeamsError("not signed in: Settings → Sources → Teams → Sign in")
        try:
            tok = self._token(conf, {"grant_type": "refresh_token", "refresh_token": refresh,
                                     "scope": " ".join(["offline_access"] + self.sending(conf))})
        except TeamsError as e:
            raise TeamsError("sending is not granted to this sign-in: sign in again with Replies on; if Microsoft asks "
                             "for an admin's approval, the admin grants ChatMessage.Send and ChannelMessage.Send"
                             + (f" ({e})" if e.code not in ("65001", "invalid_grant") else ""), e.code) from None
        if not self._keep(conf, tok, signin, key):
            return self.access_send(conf)  # TEAMS-3a: the sign-in changed meanwhile: a token of the new one
        return tok["access_token"]

    def get(self, conf, path, timeout=30):
        req = urllib.request.Request(self.graph() + path, headers={"Authorization": "Bearer " + self.access(conf), "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): the permission may not be granted") from None
            raise

    def get_send(self, conf, path, headers=None, timeout=30):
        """A GET with the send token (TEAMS-13: the directory, read only with New chats on)."""
        req = urllib.request.Request(self.graph() + path, headers={"Authorization": "Bearer " + self.access_send(conf),
                                                                    "Accept": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): the directory may not be granted; sign in again with New chats on") from None
            if e.code == 404:
                raise TeamsError("no such person in the directory") from None
            raise TeamsError(f"Microsoft Graph did not take it (HTTP {e.code})") from None

    def people(self, conf, q, top=10):
        """TEAMS-13: people of the organization whose name or address starts with `q` (the directory's own search)."""
        q = re.sub(r'["\\]', "", q or "").strip()[:64]
        if len(q) < 2:
            return []
        search = f'"displayName:{q}" OR "mail:{q}" OR "userPrincipalName:{q}"'
        r = self.get_send(conf, "/users?" + urllib.parse.urlencode({"$search": search, "$top": str(top),
                                                                     "$select": "id,displayName,mail,userPrincipalName,jobTitle"}),
                          headers={"ConsistencyLevel": "eventual"})
        return [self._person(u) for u in r.get("value") or [] if u.get("id")]

    def person(self, conf, uid):
        """One person by id: the dialog says whom a new chat goes to by what the directory says, not what was asked."""
        u = self.get_send(conf, f"/users/{urllib.parse.quote(str(uid), safe='')}?$select=id,displayName,mail,userPrincipalName,jobTitle")
        return self._person(u)

    @staticmethod
    def _person(u):
        return {"id": u.get("id"), "name": u.get("displayName") or "", "mail": u.get("mail") or u.get("userPrincipalName") or "",
                "title": u.get("jobTitle") or ""}

    @staticmethod
    def message(text):
        """TEAMS-6 (#750): the body of a message the user confirmed, as it reads in the dialog. Teams does not show a
        plain-text body's line breaks, so it goes as HTML made only from the escaped text: a line break is <br>, a run
        of spaces stays and so does a line's indent, a tab as four spaces (#752); no tag, mention or link comes from the
        text itself."""
        def line(ln):
            ln = ln.replace("\t", "    ")
            lead = len(ln) - len(ln.lstrip(" "))
            return "&nbsp;" * lead + re.sub(r" (?= )", "&nbsp;", ln[lead:])
        lines = html.escape(text).replace("\r\n", "\n").replace("\r", "\n").split("\n")
        return {"body": {"contentType": "html", "content": "<br>".join(line(ln) for ln in lines)}}

    def post(self, conf, path, body, timeout=30):
        """A POST of JSON as me (TEAMS-6: a message the user confirmed in the system's dialog), with the send token;
        through access_send(), so TEAMS-7 is asked first."""
        req = urllib.request.Request(self.graph() + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": "Bearer " + self.access_send(conf), "Content-Type": "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise TeamsError(f"rate limited, retry after {e.headers.get('Retry-After', '?')} s") from None
            if e.code in (401, 403):
                raise TeamsError(f"Microsoft Graph refused it (HTTP {e.code}): sending may not be granted; sign in again with Replies on") from None
            raise TeamsError(f"Microsoft Graph did not take it (HTTP {e.code})") from None

    def check(self, conf):
        """Who is signed in (TEAMS-5)."""
        for k in ("tenant", "client_id"):
            if not conf.get(k):
                return {"ok": False, "detail": f"no {k}"}
        self.gate()
        if not self.signed_in(conf):
            return {"ok": False, "detail": "not signed in yet: press Sign in"}
        me = self.get(conf, "/me?$select=displayName")
        return {"ok": True, "detail": f"Teams: {me.get('displayName') or '?'}"}
