"""Calendars by an iCal address: Google's "secret address in iCal format", a published Outlook calendar, iCloud...
Config source "ical": {"url": "https://calendar.google.com/calendar/ical/.../basic.ics" (or $NAME / keychain:NAME,
the address is a secret), "name": "a label", "email": "my address in it (for my answer to invitations)"}.

Only what the board needs: events of a time window, with recurring ones (RRULE: daily, weekly, monthly, yearly with
INTERVAL, COUNT, UNTIL, BYDAY, BYMONTHDAY, BYMONTH), EXDATE and moved occurrences (RECURRENCE-ID) expanded.
"""
import datetime as dt, hashlib, re, urllib.parse, urllib.request

from zoneinfo import ZoneInfo


LOCAL = dt.datetime.now().astimezone().tzinfo
DAYS = ["MO", "TU", "WE", "TH", "FR", "SA", "SU"]
UTC = dt.timezone.utc


class NotICal(ValueError):
    """The address answered with something that is not a calendar (its text never names the address: it is a secret)."""


def check(url, text):
    """Raise NotICal when text is not an iCalendar file: a web page (the calendar's page rather than its feed), an
    empty answer, or anything else."""
    if "BEGIN:VCALENDAR" in text[:2000].upper():
        return
    host = urllib.parse.urlsplit(url).netloc.lower()
    if "<html" in text[:1000].lower() or "<!doctype" in text[:200].lower():
        if host.endswith("calendar.google.com") and "/ical/" not in url:
            raise NotICal("this is the Google Calendar page, not its iCal feed: use “Secret address in iCal format” "
                          "(Google Calendar → Settings → the calendar → Integrate calendar)")
        if host.endswith("outlook.office.com") or host.endswith("outlook.live.com"):
            raise NotICal("this is an Outlook page, not an iCal feed: publish the calendar and use its ICS link")
        raise NotICal("the address answers with a web page, not an iCal feed (a sign-in page, or the calendar's page)")
    if not text.strip():
        raise NotICal("the address answers with nothing")
    raise NotICal("the address does not answer with an iCal calendar (no BEGIN:VCALENDAR)")


def address(conf):
    """A calendar's address from its config: the value itself, or what $NAME / keychain:NAME holds; a reference that
    holds nothing is said as such, not as urllib's "unknown url type"."""
    from ..settings import config as cfgmod
    ref = (conf.get("url") or "").strip()
    url = cfgmod.secret(ref).strip()
    if not url:
        from ..settings.i18n import UserError
        raise UserError("no_ical_url", ref=ref or "url")
    return url


def fetch(url, timeout=30):
    from .connections import ical  # it imports the config, which this module must not
    text = ical.get(url, timeout)
    check(re.sub(r"^webcal://", "https://", url.strip()), text)
    return text


def window():
    """Today and tomorrow, local time, as aware datetimes: the calendar the board shows."""
    now = dt.datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + dt.timedelta(days=2)


def _unescape(v):
    return re.sub(r"\\([nN,;\\])", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def _lines(text):
    """(name, params, value) for each content line, folded lines joined."""
    for line in re.sub(r"\r?\n[ \t]", "", text).splitlines():
        m = re.match(r"([A-Za-z0-9-]+)((?:;[^:;]+=(?:\"[^\"]*\"|[^:;]*))*):(.*)", line)
        if not m:
            continue
        params = {}
        for p in re.findall(r";([^=;]+)=(\"[^\"]*\"|[^:;]*)", m.group(2)):
            params[p[0].upper()] = p[1].strip('"')
        yield m.group(1).upper(), params, m.group(3)


def parse(text):
    """The calendar's name and its events, each a dict of property -> list of (params, value)."""
    events, cur, name = [], None, ""
    for k, params, v in _lines(text):
        if k == "BEGIN":
            if v.upper() == "VEVENT":
                cur = {}
        elif k == "END":
            if v.upper() == "VEVENT" and cur is not None:
                events.append(cur)
                cur = None
        elif cur is not None:
            cur.setdefault(k, []).append((params, v))
        elif k == "X-WR-CALNAME":
            name = _unescape(v)
    return name, events


def _tz(tzid):
    if tzid:
        try:
            return ZoneInfo(tzid)
        except Exception:
            pass
    return LOCAL


def _when(params, v):
    """A date (all-day) or an aware datetime."""
    v = v.strip()
    if params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", v):
        return dt.datetime.strptime(v[:8], "%Y%m%d").date()
    d = dt.datetime.strptime(v[:15], "%Y%m%dT%H%M%S")
    return d.replace(tzinfo=UTC) if v.endswith("Z") else d.replace(tzinfo=_tz(params.get("TZID")))


def _duration(v):
    m = re.fullmatch(r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", v.strip())
    if not m:
        return dt.timedelta(0)
    w, d, h, mi, s = (int(x or 0) for x in m.groups()[1:])
    td = dt.timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)
    return -td if m.group(1) == "-" else td


def _instant(x):
    """A comparable moment: dates are midnight local time."""
    return x if isinstance(x, dt.datetime) else dt.datetime(x.year, x.month, x.day, tzinfo=LOCAL)


def _shift(start, day):
    """The start moved to another day, keeping its wall-clock time and time zone."""
    if isinstance(start, dt.datetime):
        return start.replace(year=day.year, month=day.month, day=day.day)
    return day


def _nth_weekday(year, month, wd, n):
    """The n-th (from 1, or from -1 at the end) weekday wd of a month, or None."""
    first = dt.date(year, month, 1)
    nxt = dt.date(year + (month == 12), month % 12 + 1, 1)
    days = [first + dt.timedelta(i) for i in range((nxt - first).days) if (first + dt.timedelta(i)).weekday() == wd]
    try:
        return days[n - 1] if n > 0 else days[n]
    except IndexError:
        return None


def _rrule(v):
    r = dict(p.split("=", 1) for p in v.split(";") if "=" in p)
    return {k.upper(): val for k, val in r.items()}


def occurrences(start, rule, until_limit):
    """Starts of a recurring event, in order, up to until_limit (an instant); the first is the event's own start."""
    freq, step = rule.get("FREQ", ""), max(1, int(rule.get("INTERVAL", 1) or 1))
    count = int(rule["COUNT"]) if rule.get("COUNT", "").isdigit() else None
    until = None
    if rule.get("UNTIL"):
        u = rule["UNTIL"]
        until = _instant(_when({}, u))
        if "T" not in u:
            until += dt.timedelta(days=1) - dt.timedelta(seconds=1)  # a date: the whole day
    byday = [(int(x[:-2]) if x[:-2] not in ("", "+") else 0, DAYS.index(x[-2:])) for x in rule.get("BYDAY", "").split(",") if x[-2:] in DAYS]
    bymd = [int(x) for x in rule.get("BYMONTHDAY", "").split(",") if re.fullmatch(r"-?\d+", x)]
    bymonth = [int(x) for x in rule.get("BYMONTH", "").split(",") if x.isdigit()]
    d0 = start.date() if isinstance(start, dt.datetime) else start
    n = 0

    def days_of(k):
        """The days of the k-th period, sorted."""
        if freq == "DAILY":
            d = d0 + dt.timedelta(days=k * step)
            return [d] if (not byday or d.weekday() in [w for _, w in byday]) and (not bymonth or d.month in bymonth) else []
        if freq == "WEEKLY":
            monday = d0 - dt.timedelta(days=d0.weekday()) + dt.timedelta(weeks=k * step)
            return sorted(monday + dt.timedelta(days=w) for w in ({w for _, w in byday} or {d0.weekday()}))
        if freq == "MONTHLY":
            y, m = divmod(d0.month - 1 + k * step, 12)
            y, m = d0.year + y, m + 1
            if bymonth and m not in bymonth:
                return []
            out = []
            nxt = dt.date(y + (m == 12), m % 12 + 1, 1)
            last = (nxt - dt.timedelta(days=1)).day
            for md in bymd:
                day = md if md > 0 else last + 1 + md
                if 1 <= day <= last:
                    out.append(dt.date(y, m, day))
            for nth, w in byday:
                if nth:
                    x = _nth_weekday(y, m, w, nth)
                    if x:
                        out.append(x)
                else:
                    out += [dt.date(y, m, i) for i in range(1, last + 1) if dt.date(y, m, i).weekday() == w]
            if not bymd and not byday and d0.day <= last:
                out.append(dt.date(y, m, d0.day))
            return sorted(set(out))
        if freq == "YEARLY":
            y = d0.year + k * step
            months = bymonth or [d0.month]
            out = []
            for m in months:
                if byday:
                    for nth, w in byday:
                        x = _nth_weekday(y, m, w, nth or 1) if nth else None
                        if x:
                            out.append(x)
                else:
                    try:
                        out.append(dt.date(y, m, bymd[0] if bymd else d0.day))
                    except ValueError:
                        pass
            return sorted(out)
        return []

    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        yield start
        return
    k = 0
    while k < 100000:
        for day in days_of(k):
            if day < d0:
                continue
            s = _shift(start, day)
            at = _instant(s)
            if (until and at > until) or at > until_limit:
                return
            n += 1
            if count and n > count:
                return
            yield s
        k += 1


def _first(ev, k):
    return ev.get(k, [({}, "")])[0]


def _text(ev, k):
    return _unescape(_first(ev, k)[1])


def _mail(v):
    return re.sub(r"(?i)^mailto:", "", v or "").strip().lower()


def owner(url, conf):
    """My address in the calendar: the configured one, or the calendar id of a Google address."""
    if conf.get("email"):
        return conf["email"].strip().lower()
    m = re.search(r"calendar\.google\.com/calendar/ical/([^/]+)/", url)
    return urllib.parse.unquote(m.group(1)).lower() if m and "@" in urllib.parse.unquote(m.group(1)) else ""


RESPONSE = {"ACCEPTED": "Accept", "TENTATIVE": "Tentative", "DECLINED": "Decline", "NEEDS-ACTION": "NoResponseReceived"}


def events(text, a, b, me="", key="ical"):
    """Occurrences overlapping [a, b) (aware datetimes), as dicts like the Exchange calendar gives."""
    _, raw = parse(text)
    moved = {}  # (uid, original start) -> the event that replaces that occurrence
    for ev in raw:
        if "RECURRENCE-ID" in ev:
            p, v = _first(ev, "RECURRENCE-ID")
            moved[(_text(ev, "UID"), _instant(_when(p, v)))] = ev
    out = []
    for ev in raw:
        if "DTSTART" not in ev:
            continue
        start = _when(*_first(ev, "DTSTART"))
        if "DTEND" in ev:
            end = _when(*_first(ev, "DTEND"))
        elif "DURATION" in ev:
            end = start + _duration(_first(ev, "DURATION")[1])
        else:
            end = start + dt.timedelta(days=1) if not isinstance(start, dt.datetime) else start
        dur = _instant(end) - _instant(start)
        uid = _text(ev, "UID")
        if "RRULE" in ev and "RECURRENCE-ID" not in ev:
            ex = set()
            for p, v in ev.get("EXDATE", []):
                for x in v.split(","):
                    try:
                        ex.add(_instant(_when(p, x)))
                    except ValueError:
                        pass
            starts = [s for s in occurrences(start, _rrule(_first(ev, "RRULE")[1]), b)
                      if _instant(s) not in ex and (uid, _instant(s)) not in moved]
        else:
            starts = [start]
        for s in starts:
            s0 = _instant(s)
            if s0 >= b or s0 + dur <= a:
                continue
            out.append(_event(ev, s, s0, dur, me, key))
    return out


def _event(ev, s, s0, dur, me, key):
    all_day = not isinstance(s, dt.datetime)
    z = lambda d: d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    org_p, org_v = _first(ev, "ORGANIZER")
    resp = "Organizer"
    if me and _mail(org_v) != me:
        for p, v in ev.get("ATTENDEE", []):
            if _mail(v) == me:
                resp = RESPONSE.get(p.get("PARTSTAT", "").upper(), "Unknown")
    uid = _text(ev, "UID")
    return {
        "id": f"{key}:{hashlib.sha1(uid.encode()).hexdigest()[:12]}:{z(s0)}",
        "subject": _text(ev, "SUMMARY"), "start": z(s0), "end": z(s0 + dur),
        "location": _text(ev, "LOCATION"), "description": _text(ev, "DESCRIPTION"),
        "conference": _text(ev, "X-GOOGLE-CONFERENCE") or _text(ev, "URL"),
        "cancelled": _text(ev, "STATUS").upper() == "CANCELLED",
        "response": resp, "busy": "Free" if _text(ev, "TRANSP").upper() == "TRANSPARENT" else "Busy",
        "all_day": all_day, "organizer": org_p.get("CN", "") or _mail(org_v),
    }


def source_key(conf):
    return "ical:" + hashlib.sha1((conf.get("url") or "").encode()).hexdigest()[:8]


def web_link(url, start_iso):
    """Google Calendar's day view for a Google address; nothing for others."""
    if "google.com" not in url:
        return None
    d = dt.datetime.strptime(start_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).astimezone(LOCAL)
    return f"https://calendar.google.com/calendar/r/day/{d.year}/{d.month}/{d.day}"
