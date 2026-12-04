"""Exchange Web Services (EWS) client shared by the calendar and mail. Config "exchange":

  {"ews_url": "https://mail.example.com/EWS/Exchange.asmx", "auth": "ntlm" | "basic",
   "user": "$MAIL_USER", "password": "$MAIL_PASSWORD", "web_url": "https://mail.example.com/owa/"}

Requests go through curl (it speaks NTLM); the credentials reach curl through its config on stdin, never the
command line, and the request body through a private temp file.
"""
import html, re

from ..settings import config as cfgmod


def settings():
    return cfgmod.source("exchange") or {}


def enabled():
    s = settings()
    return bool(s.get("ews_url") and all(cfgmod.cred_refs(s)))


def field(xml, tag):
    m = re.search(rf"<t:{tag}(?:\s[^>]*)?>(.*?)</t:{tag}>", xml, re.S)
    return html.unescape(m.group(1)) if m else ""


def item_id(xml):
    m = re.search(r'<t:ItemId Id="([^"]+)" ChangeKey="([^"]+)"', xml)
    return (m.group(1), m.group(2)) if m else (None, None)


def web_link(iid, kind="calendar", conf=None):
    """A link that opens the item in Outlook on the web, if web_url is configured."""
    base = ((conf or settings()).get("web_url") or "").rstrip("/")
    if not base or not iid:
        return None
    import urllib.parse
    view = "ICalendarItemDetailsViewModelFactory" if kind == "calendar" else "ReadMessageItem"
    return f"{base}/?ItemID={urllib.parse.quote(iid, safe='')}&exvsurl=1&viewmodel={view}"
