"""The Gmail connection (ARCH-4, SRC-1): the one way to that service."""
import imaplib, os
from mycenter.settings import config
from .base import Connection


class Gmail(Connection):
    kind = "gmail"
    HOST = "imap.gmail.com"

    def login(self, conf):
        """A logged-in IMAP connection."""
        user, pw = config.creds(conf)
        test = os.environ.get("MYCENTER_IMAP")  # host:port of a stand-in (bin/dialogues.py), as MYCENTER_SLACK_API
        if test:
            host, port = test.rsplit(":", 1)
            m: imaplib.IMAP4 = imaplib.IMAP4(host, int(port), timeout=30)
        else:
            m = imaplib.IMAP4_SSL(conf.get("host") or self.HOST, 993, timeout=30)
        m.login(user, pw.replace(" ", ""))  # Google shows app passwords in groups of four
        return m

    @staticmethod
    def inbox(m, readonly=True):
        """Select the INBOX on a logged-in connection."""
        typ, _ = m.select("INBOX", readonly=readonly)
        if typ != "OK":
            raise RuntimeError("Gmail: cannot open INBOX")
        return m

    def check(self, conf):
        m = self.inbox(self.login(conf))
        try:
            unseen = (m.uid("SEARCH", None, "UNSEEN")[1][0] or b"").split()
        finally:
            m.logout()
        return {"ok": True, "detail": f"Gmail: {len(unseen)} unread"}
