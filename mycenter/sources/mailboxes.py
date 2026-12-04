"""Mailboxes the board reads mail from. Each source kind that has mail gives one Box per account; mail.py reads their
unread inbox together. A box only reads (MAIL-1)."""
import abc, email, email.header, email.utils, html, imaplib, re, time

from ..settings import config as cfgmod
from ..settings import confgate
from ..services import connections, exchange


class Box(abc.ABC):
    """One mail account. Message ids are unique across boxes. A kind must define fetch and bodies."""
    kind = ""

    def __init__(self, conf):
        self.conf = conf

    @property
    def key(self):  # the box in a message
        return self.kind

    def my_names(self):
        """Lower-case names or addresses that mean "me" in the To line."""
        return []

    @abc.abstractmethod
    def fetch(self, unread_limit):
        """(total unread or None, [message], [error]) of the inbox's unread mail, newest first; an error that leaves
        part of it out is returned, one that leaves out everything is raised.
        A message: {id, ck (changes when the message does), subject, from, addr, received, to, cc, important, flagged,
        read}; to and cc are lower-case."""

    @abc.abstractmethod
    def bodies(self, ids):
        """{id: body text} for [(id, ck)]."""

    def web(self, mid):
        """A link that opens the message in the account's web mail, or None."""
        return None

class ExchangeBox(Box):
    """The Exchange inbox through EWS (the "exchange" source)."""
    kind = "exchange"
    MAIL = r"<t:(Message|MeetingRequest|MeetingCancellation|MeetingResponse|PostItem)>(.*?)</t:\1>"
    UNREAD = ('<t:IsEqualTo><t:FieldURI FieldURI="message:IsRead"/><t:FieldURIOrConstant><t:Constant Value="false"/>'
              '</t:FieldURIOrConstant></t:IsEqualTo>')

    def __init__(self, conf):
        super().__init__(conf)
        self._names = None

    def call(self, body, timeout=60):
        return connections.exchange.call(body, timeout=timeout, conf=self.conf)

    def my_names(self):
        if self._names is None:
            login = cfgmod.creds(self.conf, required=False)[0]
            try:
                out = self.call(f'<m:ResolveNames ReturnFullContactData="false"><m:UnresolvedEntry>{html.escape(login)}'
                                '</m:UnresolvedEntry></m:ResolveNames>', timeout=30)
                self._names = [n.lower() for n in re.findall(r"<t:Name>(.*?)</t:Name>", out)[:1]] or [login.lower()]
            except Exception:
                return [login.lower()]
        return self._names

    # system folders, by EWS's names: neither they nor what lies under them is a folder of the user's own mail
    def _find(self, limit, restriction=None):
        props = "".join(f'<t:FieldURI FieldURI="{f}"/>' for f in ("item:Subject", "item:DateTimeReceived", "message:From",
                                                                    "item:DisplayTo", "item:DisplayCc", "item:Importance",
                                                                    "item:Flag", "message:IsRead"))
        out = self.call(
            f'<m:FindItem Traversal="Shallow"><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:AdditionalProperties>{props}'
            f'</t:AdditionalProperties></m:ItemShape><m:IndexedPageItemView MaxEntriesReturned="{limit}" Offset="0" BasePoint="Beginning"/>'
            + (f'<m:Restriction>{restriction}</m:Restriction>' if restriction else '') + '<m:SortOrder><t:FieldOrder Order="Descending">'
            '<t:FieldURI FieldURI="item:DateTimeReceived"/></t:FieldOrder></m:SortOrder>'
            + '<m:ParentFolderIds><t:DistinguishedFolderId Id="inbox"/></m:ParentFolderIds></m:FindItem>')
        total = re.search(r'TotalItemsInView="(\d+)"', out)
        return (int(total.group(1)) if total else None), [x for _, x in re.findall(self.MAIL, out, re.S)]

    def _message(self, x):
        f = lambda tag: exchange.field(x, tag)
        iid, ck = exchange.item_id(x)
        return {"id": iid, "ck": ck, "subject": f("Subject"), "from": f("Name"), "addr": f("EmailAddress"),
                "received": f("DateTimeReceived"), "to": f("DisplayTo").lower(), "cc": f("DisplayCc").lower(),
                "important": f("Importance") == "High", "flagged": f("FlagStatus") == "Flagged", "read": f("IsRead") == "true"}

    def fetch(self, unread_limit):
        total, raw = self._find(unread_limit, self.UNREAD)
        return total, [self._message(x) for x in raw], []

    def bodies(self, ids):
        out = {}
        for n in range(0, len(ids), 20):
            chunk = "".join(f'<t:ItemId Id="{i}" ChangeKey="{ck}"/>' for i, ck in ids[n:n + 20])
            res = self.call('<m:GetItem><m:ItemShape><t:BaseShape>IdOnly</t:BaseShape><t:BodyType>Text</t:BodyType><t:AdditionalProperties>'
                            f'<t:FieldURI FieldURI="item:Body"/></t:AdditionalProperties></m:ItemShape><m:ItemIds>{chunk}</m:ItemIds></m:GetItem>')
            for _, x in re.findall(self.MAIL, res, re.S):
                out[exchange.item_id(x)[0]] = exchange.field(x, "Body")
        return out

    def web(self, mid):
        return exchange.web_link(mid, "mail", self.conf)

class GmailBox(Box):
    """A Gmail inbox through IMAP with an app password (the "gmail" source: {user: the address, password: the app
    password, $NAME or keychain:NAME}). Reading never marks mail read (BODY.PEEK, a read-only select); the board never
    changes mail (MAIL-1)."""
    kind = "gmail"
    HOST = "imap.gmail.com"

    def __init__(self, conf):
        super().__init__(conf)
        self.user = (conf.get("user") or "").strip()
        self._msgid = {}  # message id -> Gmail's X-GM-MSGID, for the web link

    @property
    def key(self):
        return "gmail:" + self.user.lower()

    def _login(self):
        return connections.gmail.login(self.conf)

    def _open(self, readonly=True):
        m = connections.gmail.inbox(self._login(), readonly)
        self.validity = (m.response("UIDVALIDITY")[1] or [b"0"])[0].decode()
        return m

    def my_names(self):
        return [self.user.lower()]

    def _id(self, uid):
        return f"{self.key}:{self.validity}:{uid}"

    def _uids(self, mid):
        """The IMAP uid of a message id of this box and the current mailbox, or None."""
        pre = f"{self.key}:{self.validity}:"
        return mid[len(pre):] if mid.startswith(pre) else None

    @staticmethod
    def _text(v):
        return str(email.header.make_header(email.header.decode_header(v or ""))) if v else ""

    def fetch(self, unread_limit):
        m = self._open()
        try:
            unseen = (m.uid("SEARCH", None, "UNSEEN")[1][0] or b"").split()
            return len(unseen), self._headers(m, list(reversed(unseen))[:unread_limit]), []
        finally:
            try:
                m.logout()
            except Exception:
                pass

    def _headers(self, m, want):
        """The messages of these uids (newest first, as given), from their headers."""
        out = []
        if want:
            typ, data = m.uid("FETCH", b",".join(want).decode(), "(UID FLAGS INTERNALDATE X-GM-MSGID BODY.PEEK[HEADER.FIELDS "
                              "(FROM TO CC SUBJECT IMPORTANCE X-PRIORITY)])")
            got = {}
            for part in data:
                if not isinstance(part, tuple):
                    continue
                meta, raw = part[0].decode(errors="replace"), part[1]
                uid = re.search(r"UID (\d+)", meta)
                if not uid:
                    continue
                h = email.message_from_bytes(raw)
                flags = re.search(r"FLAGS \(([^)]*)\)", meta)
                flags = flags.group(1) if flags else ""
                when = imaplib.Internaldate2tuple(part[0])
                name, addr = email.utils.parseaddr(self._text(h.get("From")))
                prio = (h.get("Importance") or "").lower() == "high" or (h.get("X-Priority") or "").strip()[:1] in ("1", "2")
                mid = self._id(uid.group(1))
                gm = re.search(r"X-GM-MSGID (\d+)", meta)
                if gm:
                    self._msgid[mid] = gm.group(1)
                got[uid.group(1).encode()] = {
                    "id": mid, "ck": "1", "subject": self._text(h.get("Subject")), "from": name or addr, "addr": addr,
                    "received": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.mktime(when))) if when else "",
                    "to": self._text(h.get("To")).lower(), "cc": self._text(h.get("Cc")).lower(), "important": prio,
                    "flagged": "\\Flagged" in flags, "read": "\\Seen" in flags}
            out = [got[u] for u in want if u in got]
        return out

    def bodies(self, ids):
        uids = [u for u in (self._uids(i) for i, _ in ids) if u]
        if not uids:
            return {}
        m = self._open()
        out = {}
        try:
            typ, data = m.uid("FETCH", ",".join(uids), "(UID BODY.PEEK[]<0.60000>)")  # the start is enough for a preview
            for part in data:
                if not isinstance(part, tuple):
                    continue
                uid = re.search(r"UID (\d+)", part[0].decode(errors="replace"))
                if uid:
                    out[self._id(uid.group(1))] = self._plain(email.message_from_bytes(part[1]))
        finally:
            try:
                m.logout()
            except Exception:
                pass
        return out

    @staticmethod
    def _plain(msg):
        """The text of a message: its text/plain part, else its HTML without tags."""
        parts = list(msg.walk()) if msg.is_multipart() else [msg]
        for want in ("text/plain", "text/html"):
            for p in parts:
                if p.get_content_type() != want or p.get("Content-Disposition", "").startswith("attachment"):
                    continue
                try:
                    text = (p.get_payload(decode=True) or b"").decode(p.get_content_charset() or "utf-8", errors="replace")
                except LookupError:
                    text = (p.get_payload(decode=True) or b"").decode("utf-8", errors="replace")
                if want == "text/html":
                    text = html.unescape(re.sub(r"<(script|style)[^>]*>.*?</\1>|<[^>]+>", " ", text, flags=re.S | re.I))
                return text
        return ""

    def web(self, mid):
        gm = self._msgid.get(mid)
        return f"https://mail.google.com/mail/u/?authuser={self.user}#all/{int(gm):x}" if gm else None

KINDS = {"exchange": ExchangeBox, "gmail": GmailBox}
_boxes = {}  # (kind, config as text) -> Box, so a box keeps what it learned (my names) while its config stays the same


_conv = {"of": None, "cfg": None}


def config():
    """The config as the board reads it: old mail rules read as what is left of them (mail.converted). Kept while the
    file stays the same."""
    raw = cfgmod.get()
    if _conv["of"] is not raw:
        _conv.update(of=raw, cfg=confgate.convert(raw))
    return _conv["cfg"]


def boxes():
    """The mailboxes of the switched-on sources that have mail, but those whose mail is left out ("read_mail": false)."""
    import json
    out = []
    for kind, cls in KINDS.items():
        for conf in cfgmod.sources(kind, config()):
            if kind == "exchange" and not (conf.get("ews_url") and all(cfgmod.cred_refs(conf))):
                continue
            if kind == "gmail" and not (conf.get("user") and conf.get("password")):
                continue
            if conf.get("read_mail") is False:
                continue
            k = (kind, json.dumps(conf, sort_keys=True))
            if k not in _boxes:
                _boxes[k] = cls(conf)
            out.append(_boxes[k])
    return out
