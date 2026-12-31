"""TEAMS-1..5 (#253): signing in to Microsoft Teams: the authorization code flow with PKCE on a loopback listener, the
refresh token only in the keychain, errors in plain words. Microsoft's answers are written by hand in the shape of its
documented responses; no real tenant."""
import io, json, time, unittest, urllib.error, urllib.parse, urllib.request
from unittest import mock

from home import TMP  # noqa: F401  first: the test home, before mycenter reads it
from mycenter.board import configure
from mycenter.services import connections
from mycenter.services.kinds import teams as kteams
from mycenter.settings import config

CONF = {"tenant": "11111111-aaaa-bbbb-cccc-000000000001", "client_id": "22222222-aaaa-bbbb-cccc-000000000002", "name": "Work"}
TOKEN = {"token_type": "Bearer", "scope": "User.Read Chat.Read", "expires_in": 3599, "access_token": "at-1", "refresh_token": "rt-1"}


def answer(body):
    r = mock.MagicMock()
    r.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
    return r


def refusal(code, desc="x"):
    return urllib.error.HTTPError("https://login", 400, "Bad Request", {}, io.BytesIO(json.dumps(
        {"error": "invalid_client", "error_description": f"AADSTS{code}: {desc}", "error_codes": [int(code)]}).encode()))


class Flow(unittest.TestCase):
    def setUp(self):
        self.kept = {}
        self.posts = []
        self.t = connections.teams
        self.t._access.clear()
        self.p = [mock.patch.object(config, "keychain_set", lambda s, v: (self.kept.__setitem__(s, v) if v else self.kept.pop(s, None)) or True),
                  mock.patch.object(config, "keychain", lambda s: self.kept.get(s, "") or ("s3cret" if s == "mycenter.teams.secret" else ""))]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        self.t._access.clear()

    def token_endpoint(self, *answers):
        it = iter(answers)
        def urlopen(req, timeout=30):
            self.posts.append((req.full_url, dict(urllib.parse.parse_qsl(req.data.decode()))))
            a = next(it)
            if isinstance(a, Exception):
                raise a
            return answer(a)
        return mock.patch.object(urllib.request, "urlopen", urlopen)

    def test_the_sign_in_page(self):
        v, c = self.t.pkce()
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.t.authorize_url(CONF, "http://localhost:5001", "st", c)).query))
        self.assertEqual((q["response_type"], q["code_challenge_method"], q["redirect_uri"], q["state"]), ("code", "S256", "http://localhost:5001", "st"))
        self.assertIn("offline_access", q["scope"])
        self.assertNotIn("Send", q["scope"])  # TEAMS-6 (#503): Replies off, reading only
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.t.authorize_url({**CONF, "send": True}, "http://localhost:1", "s", c)).query))
        self.assertIn("ChatMessage.Send ChannelMessage.Send", q["scope"])  # Replies on: consent to send at sign-in
        self.assertIn("ChannelMessage.Read.All", q["scope"])
        self.assertNotIn("devicecode", self.t.authorize_url(CONF, "http://localhost:1", "s", c))
        self.assertGreaterEqual(len(v), 43)

    def test_the_refresh_token_goes_only_to_the_keychain(self):
        with self.token_endpoint(TOKEN):
            self.t.redeem(CONF, "code-1", "http://localhost:5001", "ver")
        self.assertEqual(self.kept, {self.t.store(CONF): "rt-1"})
        self.assertEqual(self.posts[0][1]["code_verifier"], "ver")
        self.assertNotIn("client_secret", self.posts[0][1])  # no secret set: none sent
        self.assertNotIn("rt-1", json.dumps(config.user_config()))  # TEAMS-3: never in the config
        self.assertEqual(self.t.access(CONF), "at-1")  # in memory

    def test_a_public_app_gets_the_code_again_without_the_secret(self):
        conf = {**CONF, "secret": "keychain:mycenter.teams.secret"}
        with self.token_endpoint(refusal("700025"), TOKEN):
            self.t.redeem(conf, "code-1", "http://localhost:5001", "ver")
        self.assertEqual([p[1].get("client_secret") for p in self.posts], ["s3cret", None])
        self.assertIn(self.t.store(conf), self.kept)

    def test_errors_in_plain_words(self):
        with self.token_endpoint(refusal("53000", "Device is not in required device state: compliant.")):
            with self.assertRaises(kteams.TeamsError) as e:
                self.t.redeem(CONF, "c", "http://localhost:1", "v")
        self.assertIn("compliant device", str(e.exception))
        with self.token_endpoint(refusal("7000218")):
            with self.assertRaises(kteams.TeamsError) as e:
                self.t.redeem(CONF, "c", "http://localhost:1", "v")
        self.assertIn("client secret", str(e.exception))

    def test_refresh_and_an_expired_sign_in(self):
        self.kept[self.t.store(CONF)] = "rt-old"
        with self.token_endpoint({**TOKEN, "access_token": "at-2", "refresh_token": "rt-2"}):
            self.assertEqual(self.t.access(CONF), "at-2")
        self.assertEqual(self.posts[0][1]["refresh_token"], "rt-old")
        self.assertEqual(self.kept[self.t.store(CONF)], "rt-2")  # rotated
        self.t._access.clear()
        with self.token_endpoint(refusal("700082", "The refresh token has expired")):
            with self.assertRaises(kteams.TeamsError):
                self.t.access(CONF)
        self.assertNotIn(self.t.store(CONF), self.kept)  # signed out: the user signs in again
        self.assertFalse(self.t.check(CONF)["ok"])

    def test_replies_on_sending_has_its_own_token(self):
        """TEAMS-6 (#503): with Replies on the sign-in asks for the send permissions; reading still asks only for its
        own, and a reply gets its own token, so a sign-in without sending keeps reading."""
        conf = {**CONF, "send": True}
        with self.token_endpoint(TOKEN):
            self.t.redeem(conf, "code-1", "http://localhost:5001", "ver")
        self.assertIn("ChatMessage.Send", self.posts[0][1]["scope"])
        self.t._access.clear()
        with self.token_endpoint({**TOKEN, "access_token": "at-read"}, {**TOKEN, "access_token": "at-send", "refresh_token": "rt-2"}):
            self.assertEqual(self.t.access(conf), "at-read")
            self.assertEqual(self.t.access_send(conf), "at-send")
        self.assertNotIn("Send", self.posts[1][1]["scope"], "the feed's token never asks to send")
        self.assertEqual(self.posts[2][1]["scope"], "offline_access ChatMessage.Send ChannelMessage.Send")
        self.assertEqual(self.kept[self.t.store(conf)], "rt-2")  # rotated
        self.assertEqual((self.t.access(conf), self.t.access_send(conf)), ("at-read", "at-send"))  # each kept in memory

    def test_sending_refused_keeps_reading(self):
        conf = {**CONF, "send": True}
        self.kept[self.t.store(conf)] = "rt-1"
        with self.token_endpoint({**TOKEN, "access_token": "at-read"}, refusal("65001", "consent required")):
            self.assertEqual(self.t.access(conf), "at-read")
            with self.assertRaises(kteams.TeamsError) as e:
                self.t.access_send(conf)
        self.assertIn("ChatMessage.Send", str(e.exception))
        self.assertIn("sign in again with Replies on", str(e.exception))
        self.assertEqual(self.kept[self.t.store(conf)], "rt-1", "the read sign-in stays")
        self.assertEqual(self.t.access(conf), "at-read")
        with self.assertRaises(kteams.TeamsError) as e:
            self.t.access_send(CONF)  # Replies off: nothing is asked of Microsoft
        self.assertIn("replies are off", str(e.exception))
        self.assertEqual(len(self.posts), 2)

    def test_another_sign_in_ends_the_one_before(self):
        """TEAMS-3a (#752): after signing in as another account no token of the one before is used, the send token too."""
        conf = {**CONF, "send": True}
        self.kept[self.t.store(conf)] = "rt-a"
        self.t._access[self.t.store(conf)] = ("at-read-a", time.time() + 600)
        self.t._access[self.t.store(conf) + ":send"] = ("at-send-a", time.time() + 600)
        with self.token_endpoint({**TOKEN, "access_token": "at-read-b", "refresh_token": "rt-b"},
                                 {**TOKEN, "access_token": "at-send-b", "refresh_token": "rt-b2"}):
            self.t.redeem(conf, "code-b", "http://localhost:1", "v")
            self.assertEqual(self.t.access(conf), "at-read-b")
            self.assertEqual(self.t.access_send(conf), "at-send-b", "a send token of the new sign-in, asked for again")
        self.assertEqual(self.posts[1][1]["refresh_token"], "rt-b")

    def test_a_failed_sign_in_keeps_the_one_before(self):
        self.kept[self.t.store(CONF)] = "rt-a"
        self.t._access[self.t.store(CONF)] = ("at-a", time.time() + 600)
        with self.token_endpoint(refusal("50011", "redirect")), self.assertRaises(kteams.TeamsError):
            self.t.redeem(CONF, "c", "http://localhost:1", "v")
        self.assertEqual((self.t.access(CONF), self.kept[self.t.store(CONF)]), ("at-a", "rt-a"))

    def test_a_refresh_during_the_switch_waits_for_it(self):
        """TEAMS-3a (#758): a send token asked while the new sign-in is being kept (the keychain is slow) waits, then is
        asked with the new sign-in's refresh token: never reading as B and sending as A."""
        import threading
        conf = {**CONF, "send": True}
        self.kept[self.t.store(conf)] = "rt-a"
        got, waited = [], []
        real_set = config.keychain_set

        def slow_set(store, value):
            if value == "rt-b":
                th = threading.Thread(target=lambda: got.append(self.t.access_send(conf)))
                th.start(); th.join(0.3); waited.append(th.is_alive()); self.th = th
            return real_set(store, value)
        with self.token_endpoint({**TOKEN, "access_token": "at-read-b", "refresh_token": "rt-b"},
                                 {**TOKEN, "access_token": "at-send-b", "refresh_token": "rt-b2"}), \
                mock.patch.object(config, "keychain_set", slow_set):
            self.t.redeem(conf, "code-b", "http://localhost:1", "v")
            self.th.join(5)
        self.assertEqual(waited, [True], "it waited for the sign-in to be kept")
        self.assertEqual(self.posts[1][1]["refresh_token"], "rt-b")
        self.assertEqual((got, self.t.access(conf), self.t.access_send(conf)), (["at-send-b"], "at-read-b", "at-send-b"))

    def test_the_keychain_refusing_keeps_the_sign_in_before_whole(self):
        """TEAMS-3a (#758): the new sign-in's refresh token not kept, or none given: the one before stays, all of it."""
        conf = {**CONF, "send": True}
        for why, answer_, keychain_ok in (("keychain", {**TOKEN, "access_token": "at-b", "refresh_token": "rt-b"}, False),
                                          ("no refresh token", {**TOKEN, "access_token": "at-b", "refresh_token": ""}, True)):
            with self.subTest(why):
                self.kept[self.t.store(conf)] = "rt-a"
                self.t._access[self.t.store(conf)] = ("at-read-a", time.time() + 600)
                self.t._access[self.t.store(conf) + ":send"] = ("at-send-a", time.time() + 600)
                before = self.t.signin(conf)
                with self.token_endpoint(answer_), mock.patch.object(config, "keychain_set", lambda s, v: keychain_ok), \
                        self.assertRaises(kteams.TeamsError):
                    self.t.redeem(conf, "code-b", "http://localhost:1", "v")
                self.assertEqual((self.t.signin(conf), self.kept[self.t.store(conf)]), (before, "rt-a"))
                self.assertEqual((self.t.access(conf), self.t.access_send(conf)), ("at-read-a", "at-send-a"))

    def test_a_refusal_for_an_ended_sign_in_does_not_sign_the_new_one_out(self):
        self.kept[self.t.store(CONF)] = "rt-a"

        def urlopen(req, timeout=30):
            with self.t._lock:  # the user signs in as B while A's refresh is on its way, then A's is refused for good
                self.t._new_signin(CONF); self.kept[self.t.store(CONF)] = "rt-b"
            raise urllib.error.HTTPError("https://login", 400, "Bad Request", {}, io.BytesIO(json.dumps(
                {"error": "invalid_grant", "error_description": "AADSTS70008: expired", "error_codes": [70008]}).encode()))
        with mock.patch.object(urllib.request, "urlopen", urlopen), self.assertRaises(kteams.TeamsError):
            self.t.access(CONF)
        self.assertEqual(self.kept[self.t.store(CONF)], "rt-b", "B's sign-in stays")

    def test_a_refresh_for_an_ended_sign_in_keeps_nothing(self):
        """TEAMS-3a: a refresh on its way while the user signs in again: its answer is dropped, the new sign-in's kept."""
        for ask in ("access", "access_send"):
            with self.subTest(ask):
                conf = {**CONF, "send": True}
                self.t._access.clear()
                self.kept[self.t.store(conf)] = "rt-a"
                answers = iter([{**TOKEN, "access_token": "at-a", "refresh_token": "rt-a2"},
                                {**TOKEN, "access_token": "at-b", "refresh_token": "rt-b2"}])

                def urlopen(req, timeout=30):
                    a = next(answers)
                    if a["access_token"] == "at-a":  # the user signs in as B while A's refresh is on its way
                        self.t._new_signin(conf)
                        self.kept[self.t.store(conf)] = "rt-b"
                        if ask == "access":
                            self.t._access[self.t.store(conf)] = ("at-b-read", time.time() + 600)
                    return answer(a)
                with mock.patch.object(urllib.request, "urlopen", urlopen):
                    got = getattr(self.t, ask)(conf)
                self.assertEqual(got, "at-b-read" if ask == "access" else "at-b")
                self.assertNotEqual(self.kept[self.t.store(conf)], "rt-a2", "A's rotated refresh token is not kept")
                self.assertNotIn("at-a", [v[0] for v in self.t._access.values()])

    def test_a_reply_posts_with_the_send_token(self):
        conf = {**CONF, "send": True}
        self.t._access[self.t.store(conf)] = ("at-read", time.time() + 600)
        self.t._access[self.t.store(conf) + ":send"] = ("at-send", time.time() + 600)
        seen = []
        def urlopen(req, timeout=30):
            seen.append(req.headers.get("Authorization"))
            return answer({"id": "m1"})
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            self.t.post(conf, "/chats/19%3Aa/messages", {"body": {"contentType": "text", "content": "hi"}})
            self.t.get(conf, "/me")
        self.assertEqual(seen, ["Bearer at-send", "Bearer at-read"])

    def test_new_chats_ask_for_more_at_sign_in(self):
        """TEAMS-13: New chats on, the sign-in asks to start chats, read the directory and send; reading still does not."""
        conf = {**CONF, "new_chats": True}
        v, c = self.t.pkce()
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.t.authorize_url(conf, "http://localhost:1", "s", c)).query))
        for s in ("Chat.Create", "User.ReadBasic.All", "ChatMessage.Send"):
            self.assertIn(s, q["scope"])
        self.assertNotIn("Chat.Create", " ".join(self.t.scopes({**CONF, "send": True})), "Replies alone never ask for it")
        self.kept[self.t.store(conf)] = "rt-1"
        seen = []
        def urlopen(req, timeout=30):
            if req.data:
                seen.append(("token", dict(urllib.parse.parse_qsl(req.data.decode()))["scope"]))
                return answer(TOKEN)
            seen.append((req.full_url, req.headers.get("Consistencylevel")))
            return answer({"value": [{"id": "u1", "displayName": "Pat Doe", "userPrincipalName": "pat@example.test"}]})
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            self.assertEqual(self.t.people(conf, 'Pa"t'), [{"id": "u1", "name": "Pat Doe", "mail": "pat@example.test", "title": ""}])
            self.assertEqual(self.t.people(conf, "P"), [], "too short: not asked")
        self.assertIn("Chat.Create", seen[0][1])
        url, consistency = seen[1]
        self.assertEqual(consistency, "eventual")
        self.assertIn('"displayName:Pat"', urllib.parse.unquote_plus(url))
        self.assertEqual(len(seen), 2)

    def test_check_says_who(self):
        self.t._access[self.t.store(CONF)] = ("at-1", time.time() + 600)
        self.kept[self.t.store(CONF)] = "rt-1"
        seen = []
        def urlopen(req, timeout=30):
            seen.append((req.full_url, req.headers.get("Authorization")))
            return answer({"displayName": "Pat Doe"})
        with mock.patch.object(urllib.request, "urlopen", urlopen):
            self.assertEqual(self.t.check(CONF), {"ok": True, "detail": "Teams: Pat Doe"})
        self.assertEqual(seen[0], ("https://graph.microsoft.com/v1.0/me?$select=displayName", "Bearer at-1"))

    def test_the_loopback_listener(self):
        """TEAMS-2: the browser comes back to the board's own listener; only the answer with our state counts."""
        got = []
        with mock.patch.object(self.t, "redeem", lambda conf, code, redirect, verifier: got.append((code, redirect))):
            r = configure.teams_auth("signin", dict(CONF))
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["url"]).query))
            back = q["redirect_uri"]
            self.assertTrue(back.startswith("http://localhost:"))
            local = back.replace("localhost", "127.0.0.1")
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(local + "/?code=evil&state=wrong", timeout=5)
            self.assertEqual(configure.teams_auth("status", dict(CONF))["state"], "waiting")
            with urllib.request.urlopen(local + "/?code=good&state=" + q["state"], timeout=5) as page:
                self.assertIn(b"Signed in", page.read())
        self.assertEqual(got, [("good", back)])
        self.assertEqual(configure.teams_auth("status", dict(CONF))["state"], "done")

    def test_a_refusal_in_the_browser(self):
        r = configure.teams_auth("signin", dict(CONF))
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(r["url"]).query))
        local = q["redirect_uri"].replace("localhost", "127.0.0.1")
        err = urllib.parse.urlencode({"error": "access_denied", "state": q["state"],
                                      "error_description": "AADSTS53003: Access has been blocked by Conditional Access policies."})
        with urllib.request.urlopen(local + "/?" + err, timeout=5) as page:
            self.assertIn(b"failed", page.read())
        st = configure.teams_auth("status", dict(CONF))
        self.assertEqual(st["state"], "failed")
        self.assertIn("Conditional Access blocked", st["error"])


class Keychain(unittest.TestCase):
    def test_the_value_goes_on_stdin(self):
        """TEAMS-3: never in a command's arguments, where another program could read it."""
        calls = []
        def run(cmd, **kw):
            calls.append((cmd, kw.get("input")))
            return mock.Mock(returncode=0)
        with mock.patch.object(config.sys, "platform", "darwin"), mock.patch.object(config.subprocess, "run", run):
            self.assertTrue(config.keychain_set("mycenter.teams.refresh.x", 'tok"en'))
        cmd, stdin = calls[0]
        self.assertEqual(cmd, ["security", "-i"])
        self.assertNotIn("tok", " ".join(cmd))
        self.assertIn('-w "tok\\"en"', stdin)
        config._keychain.clear()


if __name__ == "__main__":
    unittest.main()


ORG, OTHER = "00000000-0000-4000-8000-0000000000c1", "00000000-0000-4000-8000-0000000000c2"


class Gate(Flow):
    """TEAMS-7 strictly (#409): while Teams' rule names a Claude organization, the whole source works only under it.
    Claude Code's account is a config folder of the test's own: the real one on this computer never decides."""
    def setUp(self):
        super().setUp()
        import os, tempfile
        from mycenter.settings import textrules
        self.d = tempfile.mkdtemp()
        self.rule = {"teams": {"agents": ["claude"], "claude_org": ORG}}
        textrules._acct.update(key=None, val=None)
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.d})
        env.start()
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            os.environ.pop(k, None)
        base = {k: v for k, v in config.get().items() if k != "text_to"}
        self.p += [env, mock.patch.object(config, "get", lambda: {**base, "text_to": self.rule})]
        self.p[-1].start()
        self.calls, self.n = [], 0
        self.signed(ORG)

    def signed(self, org):
        import os
        path = os.path.join(self.d, ".claude.json")
        with open(path, "w") as f:
            json.dump({"oauthAccount": {"organizationUuid": org}} if org else {}, f)
        self.n += 1  # a new sign-in: a new time, as Claude Code writes it
        os.utime(path, (time.time() + self.n, time.time() + self.n))

    def net(self, req, timeout=30):
        self.calls.append(req.full_url)
        return answer({"displayName": "Pat Doe", **TOKEN})

    def offs(self):
        """Every way Teams can be off, with the code said."""
        yield "so_org", lambda: self.signed(OTHER)
        yield "so_account", lambda: self.signed(None)
        yield "so_noorg", lambda: self.rule["teams"].update(claude_org="")

    def reset(self):
        self.rule = {"teams": {"agents": ["claude"], "claude_org": ORG}}
        self.signed(ORG)

    def test_on_under_its_organization(self):
        self.kept[self.t.store(CONF)] = "rt-1"
        with mock.patch.object(urllib.request, "urlopen", self.net):
            self.assertEqual(self.t.test(CONF), {"ok": True, "detail": "Teams: Pat Doe"})
            self.assertIn("url", configure.teams_auth("signin", dict(CONF)))
        self.assertEqual(configure.teams_auth("status", dict(CONF))["error"], "")
        configure.teams_auth("signout", dict(CONF))

    def test_no_rule_no_limit(self):
        self.rule = {}
        self.signed(OTHER)
        self.kept[self.t.store(CONF)] = "rt-1"
        with mock.patch.object(urllib.request, "urlopen", self.net):
            self.assertTrue(self.t.test(CONF)["ok"])
        self.rule = {"teams": {"agents": ["claude"]}}
        self.t._access.clear()
        with mock.patch.object(urllib.request, "urlopen", self.net):
            self.assertTrue(self.t.test(CONF)["ok"], "a rule without claude_org keeps only the text (SRC-12)")

    def test_off_nothing_is_asked_of_microsoft(self):
        from mycenter.board import teamsauth
        from mycenter.settings import i18n
        for code, make_off in self.offs():
            with self.subTest(code):
                self.reset()
                self.kept[self.t.store(CONF)] = "rt-1"
                self.t._access[self.t.store(CONF)] = ("at-1", time.time() + 600)  # a token from before the switch
                make_off()
                with mock.patch.object(urllib.request, "urlopen", self.net), \
                        mock.patch.object(teamsauth.http.server, "HTTPServer", side_effect=AssertionError("a listener")):
                    r = self.t.test(CONF)
                    self.assertFalse(r["ok"])
                    self.assertEqual(r["detail"], i18n.text(code, "en", src="Teams"))
                    with self.assertRaises(i18n.UserError) as e:
                        self.t.access(CONF)
                    self.assertEqual(e.exception.code, code)
                    with self.assertRaises(i18n.UserError):
                        configure.teams_auth("signin", dict(CONF))
                    with self.assertRaises(i18n.UserError):
                        self.t.redeem(CONF, "code", "http://localhost:1", "v")
                self.assertEqual(self.calls, [], "not one call to Microsoft")
                self.assertEqual(self.t._access, {}, "the token from before is dropped")
                st = configure.teams_auth("status", dict(CONF), "ru")
                self.assertEqual(st["error"], i18n.text(code, "ru", src="Teams"))
                self.assertTrue(st["signed_in"], "Sign out is still offered")
                self.assertEqual(configure.teams_auth("signout", dict(CONF)), {"ok": True})
                self.assertNotIn(self.t.store(CONF), self.kept, "Sign out always works")
                self.assertEqual(self.t.test(CONF)["detail"], i18n.text(code, "en", src="Teams"),
                                 "not signed in, Check says why Teams is off, not 'press Sign in'")

    def test_off_nothing_is_sent(self):
        """TEAMS-6, TEAMS-7: a send asks access() first: off, nothing goes to Microsoft, a token from before is not used."""
        from mycenter.settings import i18n
        self.kept[self.t.store(CONF)] = "rt-1"
        self.t._access[self.t.store(CONF)] = ("at-1", time.time() + 600)
        self.signed(OTHER)
        with mock.patch.object(urllib.request, "urlopen", self.net):
            with self.assertRaises(i18n.UserError):
                self.t.post(CONF, "/chats/19%3Aa/messages", {"body": {"contentType": "text", "content": "hi"}})
        self.assertEqual(self.calls, [])

    def test_a_sign_in_that_ends_under_another_account_is_not_kept(self):
        self.signed(ORG)
        self.signed(OTHER)
        with mock.patch.object(urllib.request, "urlopen", self.net):
            with self.assertRaises(Exception):
                self.t.redeem(CONF, "code", "http://localhost:1", "v")
        self.assertEqual(self.calls, [])
        self.assertNotIn(self.t.store(CONF), self.kept)

    def test_the_account_is_read_fresh(self):
        self.kept[self.t.store(CONF)] = "rt-1"
        with mock.patch.object(urllib.request, "urlopen", self.net):
            self.assertTrue(self.t.test(CONF)["ok"])
            self.signed(OTHER)
            self.assertFalse(self.t.test(CONF)["ok"])
            import os
            self.signed(ORG)
            with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "x"}):
                self.assertEqual(self.t.test(CONF)["detail"], i18n_text("so_account"))


def i18n_text(code):
    from mycenter.settings import i18n
    return i18n.text(code, "en", src="Teams")


def chat_msg(i, who, text, mentions=(), kind="message", deleted=False, app=False):
    """A chat message in Graph's shape (chatMessage), written by hand."""
    frm = {"application": {"id": "a-1", "displayName": who, "applicationIdentityType": "bot"}, "user": None} if app \
        else {"application": None, "user": {"id": who, "displayName": who.title(), "userIdentityType": "aadUser"}}
    return {"id": f"m{i}", "messageType": kind, "createdDateTime": f"2026-12-21T10:{i:02d}:00.000Z",
            "deletedDateTime": "2026-12-21T11:00:00Z" if deleted else None, "from": frm,
            "body": {"contentType": "html", "content": text}, "webUrl": None,
            "mentions": [{"id": k, "mentionText": n, "mentioned": {"user": {"id": u, "displayName": n}}} for k, (u, n) in enumerate(mentions)]}


def chat(cid, last_from, minutes_ago, kind="oneOnOne", topic=None, deleted=False, now=None):
    t = time.gmtime((now or NOW) - 60 * minutes_ago)
    return {"id": cid, "topic": topic, "chatType": kind, "webUrl": f"https://teams.example.com/l/chat/{cid}",
            "lastMessagePreview": {"id": "p", "createdDateTime": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", t), "isDeleted": deleted,
                                   "messageType": "message", "from": {"user": {"id": last_from}}, "body": {"content": "x"}}}


NOW = time.time()


class Chats(unittest.TestCase):
    """TEAMS-8..10: the chats that wait for me, read as me through Graph; no real tenant."""
    def setUp(self):
        from mycenter.sources import teams
        self.teams, self.paths = teams, []
        teams._me.clear()
        teams._channels.clear()
        self.chats, self.messages = [], {}
        self.p = [mock.patch.object(teams, "instances", lambda: [{**CONF, "send": True}]),
                  mock.patch.object(connections.teams, "signed_in", lambda conf: True),
                  mock.patch.object(connections.teams, "get", self.graph)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        with self.teams._lock:
            self.teams._state.update(items=[], errors=[])

    def graph(self, conf, path, timeout=30):
        self.paths.append(path)
        u = urllib.parse.urlsplit(path)
        if u.path == "/me":
            return {"id": "me"}
        if u.path == "/me/chats":
            return {"value": self.chats}
        if u.path == "/me/joinedTeams":
            return {"value": []}
        cid = urllib.parse.unquote(u.path.split("/")[3])
        return {"value": self.messages[cid][::-1]}  # newest first, as asked

    def items(self):
        self.teams.poll()
        return {i["id"]: i for i in self.teams.snapshot()["items"]}

    def test_what_is_read(self):
        """TEAMS-8: newest first with each chat's last message; mine, deleted or old ones are not read further."""
        self.chats = [chat("19:a", "bob", 5), chat("19:mine", "me", 6), chat("19:del", "bob", 7, deleted=True),
                      chat("19:b", "ann", 60 * 24 * 2), chat("19:old", "bob", 60 * 24 * 4), chat("19:older", "bob", 60 * 24 * 5)]
        self.messages = {"19:a": [chat_msg(1, "bob", "can you look at the draft?")],
                         "19:b": [chat_msg(1, "ann", "<p>the release is out</p>")]}
        got = self.items()
        self.assertEqual(set(got), {"19:a", "19:b"})
        read = [urllib.parse.unquote(urllib.parse.urlsplit(p).path) for p in self.paths if "/messages" in p]
        self.assertEqual(read, ["/me/chats/19:a/messages", "/me/chats/19:b/messages"])
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(next(p for p in self.paths if p.startswith("/me/chats?"))).query))
        self.assertEqual(q, {"$expand": "lastMessagePreview", "$orderby": "lastMessagePreview/createdDateTime desc", "$top": "50"})
        self.assertEqual(got["19:a"]["url"], "https://teams.example.com/l/chat/19:a", "the chat's own address")
        self.assertEqual(got["19:a"]["group"], "me")
        self.assertEqual(got["19:b"]["group"], "chat")
        self.assertEqual(got["19:b"]["title"], "the release is out")

    def test_at_most_so_many_chats(self):
        self.chats = [chat(f"19:{i}", "bob", i) for i in range(self.teams.CHAT_LIMIT + 5)]
        self.messages = {c["id"]: [chat_msg(1, "bob", "news")] for c in self.chats}
        self.assertEqual(len(self.items()), self.teams.CHAT_LIMIT)

    def test_a_chat_as_a_conversation(self):
        """TEAMS-9: events and deleted messages are not words; an app is a bot; a mention by id, read as one word."""
        self.chats = [chat("19:ack", "bob", 1), chat("19:event", "x", 2), chat("19:bot", "x", 3), chat("19:others", "bob", 4),
                      chat("19:me", "bob", 5, kind="group", topic="Release room"), chat("19:gone", "bob", 6)]
        self.messages = {
            "19:ack": [chat_msg(1, "me", "done"), chat_msg(2, "bob", '<at id="0">Pat Doe</at> thanks!', [("me", "Pat Doe")])],
            "19:event": [chat_msg(1, "bob", "can you check?"), chat_msg(2, "x", "<systemEventMessage/>", kind="systemEventMessage")],
            "19:bot": [chat_msg(1, "ci", "Build failed?", app=True)],
            "19:others": [chat_msg(1, "bob", '<at id="0">Ann</at> can you check?', [("ann", "Ann")])],
            "19:me": [chat_msg(1, "bob", '<at id="0">Pat Doe</at> the logs are here', [("me", "Pat Doe")])],
            "19:gone": [chat_msg(1, "bob", "can you check?"), chat_msg(2, "bob", "", deleted=True)]}
        got = self.items()
        self.assertEqual(set(got), {"19:event", "19:me", "19:gone"}, "an ack, a bot alone, a word to others: not shown")
        self.assertEqual(got["19:event"]["group"], "me", "an event after a question hides nothing")
        self.assertEqual(got["19:gone"]["group"], "me", "a deleted message is no word")
        self.assertEqual(got["19:me"]["group"], "me", "it mentions me")
        self.assertEqual((got["19:me"]["where"], got["19:me"]["title"]), ("Release room", "Pat Doe the logs are here"))
        self.assertEqual(got["19:event"]["where"], "@Bob")

    def test_asks_task_carries_what_waits_whole(self):
        """#511: Ask's task has the others' words since my last, whole (up to 4000 characters), not the row's cut line."""
        from mycenter.settings import i18n
        from mycenter.sources import teams
        long = "Как отчёт попадает в архив: через плагин сборки или через API? " * 8
        self.chats = [chat("19:q", "bob", 1)]
        self.messages = {"19:q": [chat_msg(1, "bob", "old question"), chat_msg(2, "me", "answered"),
                                  chat_msg(3, "bob", "Привет!"), chat_msg(4, "bob", long + "Есть ли тестовый стенд?")]}
        it = self.items()["19:q"]
        self.assertEqual(it["text"], "Bob: Привет!\nBob: " + long + "Есть ли тестовый стенд?", "since my last word, whole")
        self.assertLess(len(it["sub"]), 320)
        task = i18n.feed_ask("ru", "teams", it)
        self.assertIn("Есть ли тестовый стенд?", task)
        self.assertNotIn("old question", task)
        self.assertNotIn("\n", task, "one line: it is typed into the session")
        conv = {"messages": [{"who": "Bob", "shown": "x" * 5000, "mine": False}]}
        self.assertEqual(len(teams.unanswered(conv)), teams.ASK_MAX)
        self.assertTrue(teams.unanswered(conv).startswith("…"))

    def test_an_item_names_the_keys_its_chat_names(self):
        """CARD-28 (#516): a chat's item carries the issue keys its words name, newest first, so the map puts the chat
        beside the task."""
        self.chats = [chat("19:k", "bob", 1)]
        self.messages = {"19:k": [chat_msg(1, "bob", "about ABC-12 and XYZ-3"), chat_msg(2, "me", "ok, ABC-12"),
                                  chat_msg(3, "bob", "and DEF-7 now?")]}
        self.assertEqual(self.items()["19:k"]["keys"], ["DEF-7", "ABC-12", "XYZ-3"])

    def test_its_text_is_teams_text(self):
        """TEAMS-9, SRC-12: the item the feed makes is Teams' to the text gate, on every way to a model."""
        from mycenter.agents import textgate
        self.chats = [chat("19:a", "bob", 5)]
        self.messages = {"19:a": [chat_msg(1, "bob", "can you look?")]}
        item = self.items()["19:a"]
        rule = {"teams": {"agents": ["claude"], "claude_org": "00000000-0000-4000-8000-0000000000e1"}}
        with mock.patch.object(config, "get", lambda: {"text_to": rule}), \
                mock.patch.object(textgate, "claude_account", lambda: {"org": "00000000-0000-4000-8000-0000000000e2", "org_name": ""}):
            self.assertEqual(textgate.why_not("codex", item)[0], "tg_agent")
            self.assertEqual(textgate.why_not("claude", item)[0], "tg_org")

    def test_off_holds_nothing(self):
        """TEAMS-10: off (TEAMS-7), not signed in, or failed: no item of it, none kept from before, and why."""
        from mycenter.settings import i18n
        self.chats = [chat("19:a", "bob", 5)]
        self.messages = {"19:a": [chat_msg(1, "bob", "can you look?")]}
        self.assertTrue(self.items())
        off = i18n.UserError("so_org", src="Teams")
        with mock.patch.object(connections.teams, "get", mock.Mock(side_effect=off)):
            self.assertEqual(self.items(), {})
        self.assertEqual(self.teams.snapshot()["errors"], ["Teams: " + str(off)])
        self.assertTrue(self.items())
        with mock.patch.object(connections.teams, "signed_in", lambda conf: False):
            self.paths.clear()
            self.assertEqual(self.items(), {})
            self.assertEqual(self.paths, [], "not signed in: no call")
            self.assertFalse(self.teams.enabled())


class Times(unittest.TestCase):
    def test_graph_times_are_utc(self):
        from mycenter.sources import teams
        self.assertEqual(teams._epoch("2026-07-01T12:00:00.123Z"), 1782907200)  # summer: no hour off
        self.assertEqual(teams._epoch("2026-12-21T12:00:00Z"), 1797854400)
        self.assertIsNone(teams._epoch("yesterday"))


def thread(i, root, *replies, minutes_ago=5):
    """A channel thread in Graph's shape: its post with its replies ($expand=replies)."""
    at = lambda k: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(NOW - 60 * minutes_ago + k))
    post = {**root, "id": f"t{i}", "createdDateTime": at(0), "webUrl": f"https://teams.example.com/l/message/c/t{i}"}
    post["replies"] = [{**r, "id": f"t{i}r{k}", "createdDateTime": at(k), "replyToId": f"t{i}",
                        "webUrl": f"https://teams.example.com/l/message/c/t{i}r{k}"} for k, r in enumerate(replies, 1)]
    return post


class Channels(unittest.TestCase):
    """TEAMS-11: the threads of my teams' channels that mention me or that I wrote in; no real tenant."""
    GRAPH = "https://graph.microsoft.com/v1.0"

    def setUp(self):
        from mycenter.sources import teams
        self.teams, self.paths, self.pages = teams, [], {}
        teams._me.clear()
        teams._channels.clear()
        self.p = [mock.patch.object(teams, "instances", lambda: [{**CONF, "send": True}]),
                  mock.patch.object(connections.teams, "signed_in", lambda conf: True),
                  mock.patch.object(connections.teams, "get", self.graph)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()
        with self.teams._lock:
            self.teams._state.update(items=[], errors=[])

    def graph(self, conf, path, timeout=30):
        self.paths.append(path)
        u = urllib.parse.urlsplit(path)
        if u.path == "/me":
            return {"id": "me"}
        if u.path == "/me/chats":
            return {"value": []}
        if u.path == "/me/joinedTeams":
            return {"value": [{"id": "team-1", "displayName": "Platform"}]}
        if u.path.endswith("/channels"):
            return {"value": [{"id": "19:general", "displayName": "General"}]}
        return self.pages[path]

    def page(self, threads, more=None):
        first = "/teams/team-1/channels/19%3Ageneral/messages?$top=20&$expand=replies"
        self.pages[first] = {"value": threads, **({"@odata.nextLink": more} if more else {})}
        return first

    def items(self):
        self.teams.poll()
        return {i["id"]: i for i in self.teams.snapshot()["items"]}

    def m(self, who, text, mentions=()):
        return chat_msg(0, who, text, mentions)

    def test_threads_that_are_mine_to_follow(self):
        self.page([
            thread(1, self.m("bob", '<at id="0">Pat Doe</at> can you check the deploy?', [("me", "Pat Doe")])),
            thread(2, self.m("me", "the release is out"), self.m("ann", "it broke the build, can you look?")),
            thread(3, self.m("bob", '<at id="0">Pat Doe</at> fyi the logs', [("me", "Pat Doe")]), self.m("me", "thanks"), self.m("ann", "more logs here")),
            thread(4, self.m("me", "a question"), self.m("ann", "deployed")),
            thread(5, self.m("bob", "can anyone check?")),  # not mine to follow
            thread(6, self.m("ann", '<at id="0">General</at> please read'), ),  # the channel, not me
            thread(7, self.m("bob", '<at id="0">Pat Doe</at> can you check?', [("me", "Pat Doe")]), minutes_ago=60 * 24 * 5),
        ])
        got = self.items()
        self.assertEqual({k.split(":")[-1]: v["group"] for k, v in got.items()},
                         {"t1": "me", "t2": "me", "t3": "mention", "t4": "thread"})
        self.assertEqual(got["19:general:t2"]["url"], "https://teams.example.com/l/message/c/t2r1", "the message's own address")
        self.assertEqual(got["19:general:t2"]["where"], "Platform › General")
        self.assertEqual(got["19:general:t2"]["src"], "teams")

    def test_an_app_is_a_bot(self):
        bot = {**self.m("x", "Build failed: can you check?"), "from": {"application": {"id": "a", "displayName": "CI"}, "user": None}}
        hook = {**self.m("x", "can you check?"), "from": None}
        self.page([thread(1, self.m("me", "deploying"), bot), thread(2, self.m("me", "deploying"), hook)])
        self.assertEqual(self.items(), {})

    def test_pages_until_the_window(self):
        old = thread(9, self.m("bob", '<at id="0">Pat Doe</at> can you?', [("me", "Pat Doe")]), minutes_ago=60 * 24 * 4)
        nxt = self.GRAPH + "/teams/team-1/channels/19%3Ageneral/messages?$skiptoken=2"
        self.page([thread(1, self.m("ann", "noise"))], more=nxt)
        self.pages["/teams/team-1/channels/19%3Ageneral/messages?$skiptoken=2"] = {"value": [old], "@odata.nextLink": nxt + "3"}
        self.items()
        self.assertEqual(sum("/messages" in p for p in self.paths), 2, "the second page is older than the window: no third")

    def test_a_link_elsewhere_is_never_followed(self):
        self.page([thread(1, self.m("ann", "noise"))], more="https://elsewhere.example.com/steal")
        self.items()
        self.assertTrue(self.paths[-1].startswith("/teams/team-1/channels/19%3Ageneral/messages?$top=20"), "no call after the first page")
        self.assertFalse(any("elsewhere" in p for p in self.paths))

    def test_the_channel_list_is_kept_an_hour(self):
        self.page([])
        self.items()
        self.items()
        self.assertEqual(sum(p.startswith("/me/joinedTeams") for p in self.paths), 1)

    def test_a_channel_that_cannot_be_read_is_skipped_but_off_stops_all(self):
        from mycenter.settings import i18n
        first = self.page([thread(1, self.m("bob", '<at id="0">Pat Doe</at> can you?', [("me", "Pat Doe")]))])
        self.pages[first] = kteams.TeamsError("Microsoft Graph refused it (HTTP 403)")
        graph = self.graph
        def fails(conf, path, timeout=30):
            r = graph(conf, path)
            if isinstance(r, Exception):
                raise r
            return r
        with mock.patch.object(connections.teams, "get", fails):
            self.assertEqual(self.items(), {})
            self.assertEqual(self.teams.snapshot()["errors"], [])
            self.pages[first] = i18n.UserError("so_org", src="Teams")
            self.items()
            self.assertEqual(len(self.teams.snapshot()["errors"]), 1)


class AppLink(unittest.TestCase):
    def test_opens_in_the_app_when_installed(self):
        """TEAMS-8 (#507): Teams' own address opens in the Teams app when it is installed; else the web page."""
        from mycenter.sources import teams
        url = "https://teams.microsoft.com/l/chat/19%3Aa/0?tenantId=t1"
        with mock.patch.object(teams.os.path, "isdir", return_value=True):
            self.assertEqual(teams.app_url(url), "msteams:/l/chat/19%3Aa/0?tenantId=t1")
            self.assertEqual(teams.app_url("https://evil.example/l/chat"), "", "only Teams' own address")
        with mock.patch.object(teams.os.path, "isdir", return_value=False):
            self.assertEqual(teams.app_url(url), "")


class Send(unittest.TestCase):
    """TEAMS-6 (#420): a reply goes only after my click on Send in the system's own dialog, as plain text, once."""
    CHAT = {"id": "19:a", "kind": "teams", "src": "teams", "inst": 0, "where": "@Bob", "to": {"chat": "19:a"}}
    THREAD = {"id": "19:general:t1", "kind": "teams", "src": "teams", "inst": 0, "where": "Platform › General",
              "to": {"team": "team-1", "channel": "19:general", "thread": "t1"}}

    def setUp(self):
        from mycenter.board import teamssend
        from mycenter.sources import teams
        self.s, self.posts, self.asked, self.click = teamssend, [], [], True
        self.p = [mock.patch.object(teams, "instances", lambda: [{**CONF, "send": True}]),
                  mock.patch.object(teams, "snapshot", lambda: {"items": [self.CHAT, self.THREAD]}),
                  mock.patch.object(teams, "refresh_soon", lambda: None),
                  mock.patch.object(teamssend, "ask", lambda title, text: self.asked.append((title, text)) or self.click),
                  mock.patch.object(connections.teams, "gate", lambda: None),
                  mock.patch.object(connections.teams, "post", lambda conf, path, body: self.posts.append((path, body)) or {"id": "m9"})]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_sent_after_my_click_as_plain_text(self):
        text = '<at id="0">All</at> <b>done</b> & "ok"'
        self.assertEqual(self.s.send("19:a", "\n" + text + "  \n"), {"sent": True})
        self.assertEqual(self.asked, [("MY CENTER → Teams: @Bob", text)], "the dialog shows where and the exact text")
        self.assertEqual(self.posts, [("/chats/19%3Aa/messages", {"body": {"contentType": "html", "content":
                         "&lt;at id=&quot;0&quot;&gt;All&lt;/at&gt; &lt;b&gt;done&lt;/b&gt; &amp; &quot;ok&quot;"}})],
                         "no mention or markup is made from the text")

    def test_line_breaks_stay(self):
        """#750: Teams drops a plain-text body's line breaks; each one goes as <br>, a blank line too, spaces stay."""
        text = "Done:\n- the fix\r\n- its test\n\n  indented  twice"
        self.s.send("19:a", text)
        self.assertEqual(self.asked[0][1], text, "the dialog shows the lines as they are")
        self.assertEqual(self.posts[0][1], {"body": {"contentType": "html", "content":
                         "Done:<br>- the fix<br>- its test<br><br>&nbsp;&nbsp;indented&nbsp; twice"}})

    def test_the_first_lines_indent_stays(self):
        """#758: blank lines before and spaces after go; the first line's indent reaches the dialog and Teams."""
        self.s.send("19:a", "\n \n    code()\n  more  \n\n")
        self.assertEqual(self.asked[0][1], "    code()\n  more")
        self.assertEqual(self.posts[0][1]["body"]["content"], "&nbsp;&nbsp;&nbsp;&nbsp;code()<br>&nbsp;&nbsp;more")

    def test_indents_stay(self):
        """#752: a line's indent stays, one space or a tab (four), next to markup that stays text."""
        self.s.send("19:a", "if ready:\n send()\n\tdone <a href='x'>@all</a>")
        self.assertEqual(self.posts[0][1]["body"]["content"],
                         "if ready:<br>&nbsp;send()<br>&nbsp;&nbsp;&nbsp;&nbsp;done &lt;a href=&#x27;x&#x27;&gt;@all&lt;/a&gt;")

    def test_a_thread_gets_a_reply(self):
        self.s.send("19:general:t1", "on it")
        self.assertEqual(self.posts[0][0], "/teams/team-1/channels/19%3Ageneral/messages/t1/replies")

    def test_cancel_or_no_dialog_sends_nothing(self):
        self.click = False
        self.assertEqual(self.s.send("19:a", "hello"), {"sent": False})
        self.assertEqual(self.posts, [])

    def test_refused_before_any_dialog(self):
        from mycenter.settings import i18n
        for item, text, code in (("19:a", "  ", "ts_empty"), ("19:a", "x" * 4001, "ts_long"), ("19:gone", "hi", "ts_gone")):
            with self.subTest(code), self.assertRaises(i18n.UserError) as e:
                self.s.send(item, text)
            self.assertEqual(e.exception.code, code)
        with mock.patch.object(connections.teams, "gate", mock.Mock(side_effect=i18n.UserError("so_org", src="Teams"))):
            with self.assertRaises(i18n.UserError):
                self.s.send("19:a", "hi")
        from mycenter.sources import teams
        with mock.patch.object(teams, "instances", lambda: [dict(CONF)]), self.assertRaises(i18n.UserError) as e:
            self.s.send("19:a", "hi")  # #503: Replies off, the sign-in cannot send: no dialog
        self.assertEqual(e.exception.code, "ts_off")
        self.assertEqual((self.asked, self.posts), ([], []), "no dialog, nothing sent")

    def test_one_dialog_at_a_time(self):
        from mycenter.settings import i18n
        self.s._one.acquire()
        try:
            with self.assertRaises(i18n.UserError) as e:
                self.s.send("19:a", "hi")
            self.assertEqual(e.exception.code, "ts_busy")
        finally:
            self.s._one.release()
        self.assertEqual(self.posts, [])

    def test_the_text_never_goes_into_the_script(self):
        """The title and the text are arguments (macOS, Linux) or variables (Windows), never part of the script."""
        import sys
        evil = 'x" & do shell script "touch /tmp/pwned" & "'
        for plat, nt in (("darwin", "posix"), ("linux", "posix"), ("win32", "nt")):
            with self.subTest(plat), mock.patch.object(sys, "platform", plat), mock.patch.object(self.s.os, "name", nt):
                cmd, env = self.s.command("MY CENTER → Teams: @Bob", evil)
                script = " ".join(c for c in cmd if c not in (evil,))
                self.assertNotIn("touch", script)
                if plat == "win32":
                    self.assertEqual(env["MC_TEXT"], evil)
                if plat == "darwin":
                    self.assertIn('default button "Cancel"', script)
                    self.assertIn("activate", script, "in front of the browser")

    def test_the_mac_dialog_answers(self):
        import subprocess, sys
        runs = []
        def run(cmd, **kw):
            runs.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout=answer + "\n", stderr="")
        with mock.patch.object(sys, "platform", "darwin"), mock.patch.object(self.s.subprocess, "run", run):
            for answer, want in (("Send", True), ("no", False), ("Cancel", False)):
                with self.subTest(answer):
                    self.assertIs(ORIG_ASK("T", "hi"), want)  # the real ask, not the test double
        self.assertEqual(runs[0][0], "osascript")
        self.assertEqual(runs[0][-3:], ["--", "T", "hi"])

    def test_nothing_else_can_send(self):
        """No tool of a session or config tool sends; only the page's route, which asks the system's dialog."""
        import os, re
        from mycenter.board import cfgtools
        names = " ".join(t["name"] + " " + t.get("description", "") for t in cfgtools.tools()).lower()
        self.assertNotRegex(names, r"teams[^.]*send|send[^.]*teams")
        with open(os.path.join(os.path.dirname(__file__), "..", "mcp", "config_tools.json"), encoding="utf-8") as f:
            self.assertNotIn("/api/teams/send", f.read())
        callers = []
        for d, _, fs in os.walk(os.path.join(os.path.dirname(__file__), "..", "mycenter")):
            for f in fs:
                if f.endswith(".py") and not (f == "teams.py" and d.replace(os.sep, "/").endswith("services/kinds")):
                    if re.search(r"teams\.post\(", open(os.path.join(d, f), encoding="utf-8").read()):
                        callers.append(f)
        self.assertEqual(callers, ["teamssend.py"])


class SessionReply(Send):
    """TEAMS-12 (#435): a session replies through the board's tool, by TEAMS-6's dialog; only a session Teams' rule allows."""
    CLAUDE = {"agent": "claude", "entry": {"id": "c1"}}
    CODEX = {"agent": "codex", "entry": {"id": "x1"}}

    def reply(self, me, item="19:a", text="on it", rule=None):
        from mycenter.agents import textgate
        from mycenter.board import mcptools
        with mock.patch.object(textgate, "rule", lambda src: rule):
            return mcptools.teams_reply(me, {"item": item, "text": text})

    def test_a_claude_session_sends_after_my_click(self):
        self.assertIn("after the user clicked Send", self.reply(self.CLAUDE))
        self.assertEqual(self.asked, [("MY CENTER → Teams: @Bob", "on it")])
        self.assertEqual(self.posts, [("/chats/19%3Aa/messages", {"body": {"contentType": "html", "content": "on it"}})])
        self.assertIn("Sent", self.reply(self.CLAUDE, item="platform › general"), "the item by its place, if one matches")
        self.assertEqual(self.posts[-1][0], "/teams/team-1/channels/19%3Ageneral/messages/t1/replies")

    def test_a_sessions_lines_stay(self):
        """#750: a session's multi-line reply reaches Teams with its line breaks."""
        self.assertIn("Sent", self.reply(self.CLAUDE, text="Checked:\n1. the build\n2. the logs"))
        self.assertEqual(self.posts[-1][1]["body"]["content"], "Checked:<br>1. the build<br>2. the logs")

    def two_match(self):
        twin = {**self.CHAT, "id": "19:b", "to": {"chat": "19:b"}}
        from mycenter.sources import teams
        with mock.patch.object(teams, "snapshot", lambda: {"items": [self.CHAT, twin]}):
            return self.reply(self.CLAUDE, item="@bob")

    def test_cancel_says_do_not_retry(self):
        self.click = False
        self.assertIn("Do not try again unless the user asks", self.reply(self.CLAUDE))
        self.assertEqual(self.posts, [])

    def test_refused_with_no_dialog(self):
        org = {"agents": ["claude"], "claude_org": "org-1"}
        from mycenter.agents import textgate
        with mock.patch.object(textgate, "claude_account", lambda: {"org": "org-2"}):
            other_org = self.reply(self.CLAUDE, rule=org)
        for why, said in (("unknown caller", self.reply(None)), ("codex", self.reply(self.CODEX, rule=org)),
                          ("another account", other_org), ("not on the Radar", self.reply(self.CLAUDE, item="19:gone")),
                          ("empty", self.reply(self.CLAUDE, text="  ")), ("two match", self.two_match())):
            with self.subTest(why):
                self.assertIn("nothing was sent" if why not in ("empty",) else "Not sent", said)
        self.assertEqual((self.asked, self.posts), ([], []), "no dialog, nothing sent")

    def test_the_session_is_told_the_item_and_the_tool(self):
        from mycenter.board import mcptools
        from mycenter.settings import i18n
        self.assertIn("teams_reply (item: 19:a)", i18n.feed_ask("en", "teams", self.CHAT))
        self.assertNotIn("teams_reply", i18n.feed_ask("en", "teams", {**self.CHAT, "to": None}))
        text = mcptools.waits_for_me([], [{"kind": "teams", "obj": {**self.CHAT, "title": "hi"}}], time.time(), "claude")
        self.assertIn("Teams item 19:a: a reply goes with teams_reply", text)

    def test_claude_code_asks_before_the_tool(self):
        import os, subprocess, sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        out = subprocess.run([sys.executable, os.path.join(root, "hooks", "allow.py")], capture_output=True, text=True, timeout=10,
                             input=json.dumps({"tool_name": "mcp__plugin_mycenter_board__teams_reply"})).stdout
        self.assertEqual(out.strip(), "")

    def test_the_tool_server_waits_for_the_dialog(self):
        import importlib.util, os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("mcpboard", os.path.join(root, "mcp", "board.py"))
        b = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(b)
        from mycenter.board import teamssend
        self.assertGreater(b.SLOW["teams_reply"], teamssend.WAIT)
        self.assertIn("teams_reply", [t["name"] for t in b.TOOLS])


from mycenter.board import teamssend as _ts  # noqa: E402
ORIG_ASK = _ts.ask


class NewChat(unittest.TestCase):
    """TEAMS-13 (#509): a message to a person with no chat yet: the directory names them, the system's dialog asks, and
    only then the one-to-one chat is started and the text sent."""
    PAT = {"id": "u-pat", "name": "Pat Doe", "mail": "pat@example.test", "title": "QA"}
    PAM = {"id": "u-pam", "name": "Pam Doe", "mail": "pam@example.test", "title": ""}
    CLAUDE = {"agent": "claude", "entry": {"id": "c1"}}

    def setUp(self):
        from mycenter.board import teamssend
        from mycenter.sources import teams
        self.s, self.posts, self.asked, self.click, self.on = teamssend, [], [], True, True
        self.found = [self.PAT, self.PAM]
        def post(conf, path, body):
            self.posts.append((path, body))
            return {"id": "19:new"} if path == "/chats" else {"id": "m1"}
        self.p = [mock.patch.object(teams, "instances", lambda: [{**CONF, "new_chats": self.on}]),
                  mock.patch.object(teams, "refresh_soon", lambda: None),
                  mock.patch.object(teamssend, "ask", lambda title, text: self.asked.append((title, text)) or self.click),
                  mock.patch.object(connections.teams, "gate", lambda: None),
                  mock.patch.object(connections.teams, "people", lambda conf, q: list(self.found)),
                  mock.patch.object(connections.teams, "person", lambda conf, uid: next(p for p in self.found if p["id"] == uid)),
                  mock.patch.object(connections.teams, "get", lambda conf, path: {"id": "u-me"}),
                  mock.patch.object(connections.teams, "post", post)]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_sent_after_my_click_in_a_new_chat(self):
        self.assertEqual(self.s.write(0, "u-pat", "\n\nhi there "), {"sent": True, "to": "Pat Doe <pat@example.test>"})
        self.assertEqual(self.asked, [("MY CENTER → Teams: Pat Doe <pat@example.test>", "hi there")], "the directory's name, the exact text")
        (p1, chat), (p2, msg) = self.posts
        self.assertEqual((p1, chat["chatType"]), ("/chats", "oneOnOne"))
        self.assertEqual([m["user@odata.bind"] for m in chat["members"]],
                         ["https://graph.microsoft.com/v1.0/users('u-me')", "https://graph.microsoft.com/v1.0/users('u-pat')"])
        self.assertEqual((p2, msg), ("/chats/19%3Anew/messages", {"body": {"contentType": "html", "content": "hi there"}}))

    def test_no_chat_before_the_click(self):
        self.click = False
        self.assertEqual(self.s.write(0, "u-pat", "hi"), {"sent": False})
        self.assertEqual(self.posts, [], "no chat started, nothing sent")

    def test_off_no_lookup_no_dialog(self):
        from mycenter.settings import i18n
        self.on = False
        for call in (lambda: self.s.write(0, "u-pat", "hi"), lambda: self.s.people(0, "pat")):
            with self.assertRaises(i18n.UserError) as e:
                call()
            self.assertEqual(e.exception.code, "ts_off_new")
        self.found = [{**self.PAT, "id": "u') or (1"}]
        self.on = True
        with self.assertRaises(i18n.UserError) as e:
            self.s.write(0, "u') or (1", "hi")
        self.assertEqual(e.exception.code, "ts_nobody")
        self.assertEqual((self.asked, self.posts), ([], []))

    def message(self, person, me=None, rule=None):
        from mycenter.agents import textgate
        from mycenter.board import mcptools
        with mock.patch.object(textgate, "rule", lambda src: rule):
            return mcptools.teams_message(me or self.CLAUDE, {"person": person, "text": "hello"})

    def test_a_session_writes_to_one_person(self):
        said = self.message("Doe")
        self.assertIn("More than one person matches", said)
        self.assertIn("Pat Doe <pat@example.test> (QA)", said)
        self.assertEqual((self.asked, self.posts), ([], []), "two match: no dialog")
        self.assertIn("Sent to Pat Doe <pat@example.test>", self.message("PAT@example.test"), "an exact address wins")
        self.assertEqual(self.asked[0][0], "MY CENTER → Teams: Pat Doe <pat@example.test>")

    def test_a_session_is_refused_with_no_dialog(self):
        org = {"agents": ["claude"], "claude_org": "org-1"}
        self.found = []
        nobody = self.message("Nobody")
        self.found = [self.PAT]
        codex = self.message("Pat Doe", me={"agent": "codex", "entry": {"id": "x1"}}, rule=org)
        self.on = False
        off = self.message("Pat Doe")
        for why, said in (("nobody", nobody), ("codex", codex), ("off", off)):
            with self.subTest(why):
                self.assertIn("nothing was sent", said)
        self.assertIn("New chats", off)
        self.assertEqual((self.asked, self.posts), ([], []))

