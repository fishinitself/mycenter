"""The ICal connection (ARCH-4, SRC-1): the one way to that service."""
import re, urllib.request
from .base import Connection


class ICal(Connection):
    kind = "ical"

    @staticmethod
    def get(url, timeout=30):
        """The calendar's text (webcal:// read as https://)."""
        url = re.sub(r"^webcal://", "https://", url.strip())
        req = urllib.request.Request(url, headers={"User-Agent": "mycenter"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")

    def check(self, conf):
        from mycenter.services import ical  # it reads its calendars through this module
        url = ical.address(conf)
        text = ical.fetch(url)
        name, evs = ical.parse(text)
        a, b = ical.window()
        n = len(ical.events(text, a, b, ical.owner(url, conf)))
        return {"ok": True, "detail": f"{conf.get('name') or name or 'iCal'}: {len(evs)} events, {n} today and tomorrow"}
