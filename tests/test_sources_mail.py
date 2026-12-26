"""mycenter/sources: mail as a source of events: a person's mail to me from several boxes, robots, Gmail, the old rules.
Run: python3 -m unittest discover -s tests"""
import unittest

import home  # noqa: F401  (first: the test home, before mycenter reads it)
from mycenter.settings import config, confgate
from mycenter.sources import mail, mailboxes


class Mail(unittest.TestCase):
    """MAIL-2: a person's mail to me is a candidate, from every box; a robot's mail is not shown and makes its source be
    read sooner (MAIL-4); a box whose mail is left out is not read; a box that cannot be reached keeps its mail."""

    class Fake(mailboxes.Box):
        def __init__(self, key, msgs):
            super().__init__({})
            self.kind, self.msgs, self.fail = key, msgs, False

        def my_names(self):
            return ["me"]

        def fetch(self, unread_limit):
            if self.fail:
                raise RuntimeError("unreachable")
            return len(self.msgs), [dict(m) for m in self.msgs], []

        def bodies(self, ids):
            return {i: "body of " + i for i, _ in ids}

    @staticmethod
    def msg(mid, received, to="me", **kw):
        return {"id": mid, "ck": "1", "subject": "hello " + mid, "from": "Ann", "addr": "ann@example.com", "received": received,
                "to": to, "cc": "", **kw}

    def setUp(self):
        self.a = self.Fake("a", [self.msg("a1", "2026-01-02"), self.msg("a2", "2026-01-04", to="bob")])
        self.b = self.Fake("b", [self.msg("b1", "2026-01-03")])
        self.real = mailboxes.boxes, config.get
        mailboxes.boxes = lambda: [self.a, self.b]
        config.get = lambda: dict(self.real[1](), mail={})
        mail._state.update(items=[], ts=0, errors=[], why=[])

    def tearDown(self):
        mailboxes.boxes, config.get = self.real

    def ids(self):
        mail.poll()
        return [i["id"] for i in mail.snapshot()["items"]]

    def test_a_persons_mail_to_me(self):  # MAIL-2: to me and from a person; to others is not on the board (MAIL-6)
        self.a.msgs[0]["subject"] = "ABC-1: please look"  # an issue key does not take it away: it is still to me
        self.assertEqual(self.ids(), ["b1", "a1"])  # newest first across boxes
        s = mail.snapshot()
        self.assertEqual({i["id"]: (i["box"], i["group"], i["keys"]) for i in s["items"]}, {"a1": ("a", "me", ["ABC-1"]), "b1": ("b", "me", [])})
        self.assertEqual(s["items"][0]["preview"], "body of b1")
        self.assertEqual([w["verdict"] for w in mail.explain("a2")], ["other"])

    def test_a_robots_mail(self):  # MAIL-2, MAIL-4: not shown; a new one makes its source be read sooner
        calls = []
        mail.on_signal.update(pr=lambda: calls.append("pr"), jira=lambda: calls.append("jira"))
        try:
            mail.poll()
            self.b.msgs.append(self.msg("b2", "2026-01-05", **{"from": "GitHub", "addr": "notifications@github.com"}))
            self.b.msgs.append(self.msg("b3", "2026-01-05", **{"from": "Jira", "addr": "jira@example.com"}))
            self.assertEqual(self.ids(), ["b1", "a1"])
            self.assertEqual(sorted(calls), ["jira", "pr"])
            self.assertEqual(self.ids(), ["b1", "a1"])
            self.assertEqual(sorted(calls), ["jira", "pr"])  # the same mail signals once
        finally:
            mail.on_signal.update(pr=None, jira=None)
        config.get = lambda: dict(self.real[1](), mail={"robot_patterns": ["ann@"]})  # the user's robots replace the built-in list
        self.assertEqual(self.ids(), ["b2", "b3"])

    def test_unreachable_box_keeps_its_mail(self):
        mail.poll()
        self.b.fail = True
        mail.poll()
        s = mail.snapshot()
        self.assertEqual(sorted(i["id"] for i in s["items"]), ["a1", "b1"])
        self.assertEqual(s["errors"], ["b: unreachable"])  # several boxes: whose it is (CFG-28)

    def test_a_box_left_out(self):  # MAIL-1: "read_mail": false leaves a box's mail out
        mailboxes.boxes = self.real[0]
        gm = {"user": "me@gmail.com", "password": "p"}
        config.get = lambda: dict(self.real[1](), gmail=[dict(gm, read_mail=False)], exchange=None)
        self.assertEqual(mailboxes.boxes(), [])
        config.get = lambda: dict(self.real[1](), gmail=[gm], exchange=None)
        self.assertEqual([b.key for b in mailboxes.boxes()], ["gmail:me@gmail.com"])
        # MAIL-6: an old rule that hid the whole box is read as the box left out, before anything is saved
        config.get = lambda: dict(self.real[1](), gmail=[gm], exchange=None,
                                  lists=[{"title": "Mail", "preset": "mail", "mail_rules": [{"box": "gmail:me@gmail.com", "action": "hide"}]}])
        self.assertEqual(mailboxes.boxes(), [])


class Migration(unittest.TestCase):
    """MAIL-6: the mail rules of a board that was a mail client are read once as what is left of them."""

    def test_rules_to_robots_and_boxes(self):
        old = {"title": "Mail", "preset": "mail", "match": {"inbox": True}, "mail_rules": [
            {"box": "gmail:me@gmail.com", "from": "@github.com", "action": "work"},
            {"box": "gmail:me@gmail.com", "action": "hide"},
            {"subject": ["Jira performance summary"], "action": "noise"},
            {"from": ["customerportal", "@x.com"], "action": "noise"}]}
        cfg = {"lists": [{"title": "Jira", "preset": "jira"}, old], "mail": {"unread_limit": 50, "flagged_limit": 5},
               "gmail": [{"user": "Me@gmail.com", "password": "p"}], "exchange": {"ews_url": "u"}}
        out = confgate.convert(cfg)
        self.assertEqual([x["title"] for x in out["lists"] if not x.get("builtin")], ["Jira"])  # the Mail list goes
        self.assertEqual(out["gmail"], [{"user": "Me@gmail.com", "password": "p", "read_mail": False}])  # hidden whole: left out
        self.assertEqual(out["exchange"], {"ews_url": "u"})
        self.assertEqual(out["mail"], {"unread_limit": 50, "robot_patterns": mail.DEFAULT_ROBOTS + ["customerportal", "@x.com"]})
        self.assertIs(confgate.convert(out), out)  # read again: nothing more to do


class Gmail(unittest.TestCase):
    """The Gmail box against a fake IMAP server: what it reads, that it reads without marking read, where it deletes."""

    HDR = (b"From: =?utf-8?b?0JDQvdC90LA=?= <ann@example.com>\r\nTo: Me <me@gmail.com>\r\nSubject: Hello\r\n"
           b"X-Priority: 1\r\n\r\n")
    BODY = b"Content-Type: text/plain; charset=utf-8\r\n\r\nHi there, see ABC-12\r\n"

    class Fake:
        log = []

        def __init__(self, host, port, timeout=None):
            self.log.append(("connect", host))

        def login(self, user, pw):
            self.log.append(("login", user, pw))

        def select(self, box, readonly=False):
            self.log.append(("select", box, readonly))
            return "OK", [b"2"]

        def response(self, code):
            return code, [b"77"]

        def uid(self, cmd, *args):
            self.log.append(("uid", cmd) + args)
            if cmd == "SEARCH":
                return "OK", [b"5 9" if args[1] == "UNSEEN" else b"3 9"]
            if cmd == "FETCH" and "HEADER.FIELDS" in args[1]:
                return "OK", [(b'%s (UID %s FLAGS (%s) INTERNALDATE "20-Nov-2026 10:00:00 +0000" X-GM-MSGID 255 BODY[HEADER.FIELDS] {1}'
                               % (b"1", u, f), Gmail.HDR) for u, f in ((b"9", b""), (b"5", b""), (b"3", b"\\Seen \\Flagged"))]
            if cmd == "FETCH":
                return "OK", [(b"1 (UID 9 BODY[]<0> {1}", Gmail.BODY), b")"]
            return "OK", [b""]

        def list(self):
            return "OK", [b'(\\HasNoChildren \\Trash) "/" "[Gmail]/Korb"']

        def logout(self):
            pass

    def setUp(self):
        self.real = mailboxes.imaplib.IMAP4_SSL
        mailboxes.imaplib.IMAP4_SSL = self.Fake
        self.Fake.log = []
        self.box = mailboxes.GmailBox({"user": "me@gmail.com", "password": "abcd efgh"})

    def tearDown(self):
        mailboxes.imaplib.IMAP4_SSL = self.real

    def test_read(self):
        total, msgs, errors = self.box.fetch(10)
        self.assertEqual((total, [m["id"].rsplit(":", 1)[1] for m in msgs]), (2, ["9", "5"]))  # the unread, newest first
        m = msgs[0]
        self.assertEqual((m["from"], m["addr"], m["subject"], m["important"], m["to"]), ("Анна", "ann@example.com", "Hello", True, "me <me@gmail.com>"))
        self.assertEqual(m["received"], "2026-11-20T10:00:00Z")
        self.assertEqual(self.box.web(m["id"]), "https://mail.google.com/mail/u/?authuser=me@gmail.com#all/ff")
        self.assertIn(("login", "me@gmail.com", "abcdefgh"), self.Fake.log)
        self.assertIn(("select", "INBOX", True), self.Fake.log)  # read-only
        self.assertTrue(all("PEEK" in e[3] for e in self.Fake.log if e[:2] == ("uid", "FETCH")))  # never marks read
        self.assertEqual(self.box.bodies([(m["id"], "1")]), {m["id"]: "Hi there, see ABC-12\r\n"})

    def test_never_changes_mail(self):  # MAIL-1: no write at all: no flag, no move, no delete, nothing marked read
        from mycenter.sources import mailboxes
        self.box.fetch(10)
        self.box.bodies([(self.box._id("9"), "1")])
        self.assertFalse([e for e in self.Fake.log if e[:2] in (("uid", "STORE"), ("uid", "MOVE"), ("uid", "COPY"))])
        self.assertFalse(any(hasattr(c, "act") for c in (mailboxes.Box, mailboxes.ExchangeBox, mailboxes.GmailBox)))
        from mycenter.sources import mail
        self.assertFalse(hasattr(mail, "act"))


if __name__ == "__main__":
    unittest.main()
