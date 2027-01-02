"""Feeds: what the board polls in the background and shows. PRs, Jira news, mail and the calendar each read one or
more connections (the "Sources" in Settings: Jira, Bitbucket, Exchange, ...) and keep what they found for the page.

A feed module keeps its own state and snapshot; what every feed does alike lives here: the poll thread, its interval
from the feed's config section, "poll now", and the list of feeds the server starts, refreshes after a config
change and reports on (mcconfig.py status).
"""
import threading, time, traceback

_feeds = []


class Feed:
    def __init__(self, name, poll, enabled, snapshot, rules, interval, minimum=30, on_refresh=None, generic=False):
        """name: as status reports it; poll(), enabled() and snapshot(): the module's; rules(): its config section
        (a dict, or None when absent); interval: seconds between polls unless the section says "interval", never
        under minimum; on_refresh(): called on "poll now" before the poll is woken; generic: its snapshot is in the common
        item format, which the page draws without code of its own (GET /api/feed/<name>)."""
        self.name, self.poll, self.enabled, self.snapshot, self.rules = name, poll, enabled, snapshot, rules
        self.default, self.minimum, self.on_refresh, self.generic = interval, minimum, on_refresh, generic
        self._wake = threading.Event()
        self.began = 0.0  # when the last finished read began, failed or not (RAD-19: a check waits for one begun after it)
        self.failing = None  # CFG-27: since when every read failed (the first failed read's start), None when the last was clean
        self.crash = None  # #610: the last read's exception in plain words, None when it did not raise

    def interval(self):
        try:
            return max(self.minimum, int((self.rules() or {}).get("interval", self.default)))
        except (TypeError, ValueError):
            return max(self.minimum, self.default)

    def loop(self):
        """Poll while switched on, then wait for the interval or for refresh_soon()."""
        while True:
            try:
                if self.enabled():
                    t0, crash = time.time(), None
                    try:
                        self.poll()
                    except Exception as x:  # #610: a read that raises failed, whatever the last snapshot says
                        crash = (type(x).__name__ + ": " + str(x))[:300]
                        traceback.print_exc()
                    self.began, self.crash = t0, crash
                    bad = crash is not None or bool((self.snapshot() or {}).get("errors"))
                    self.failing = (self.failing or t0) if bad else None
            except Exception:
                traceback.print_exc()
            self._wake.wait(self.interval())
            self._wake.clear()

    def refresh_soon(self):
        if self.on_refresh:
            self.on_refresh()
        self._wake.set()

    def start(self):
        threading.Thread(target=self.loop, name="feed-" + self.name, daemon=True).start()


def register(feed):
    _feeds.append(feed)
    if feed.generic:  # items in the common item format look alike to the attention rules
        from ..rules import attention
        attention.register(feed.name, lambda it: {"where": it.get("where") or "", "who": it.get("who"), "key": it.get("key"),
                                                  "text": f"{it.get('title') or ''} {it.get('sub') or ''}", "state": it.get("group"),
                                                  "ts": attention.epoch(it.get("when"))})
        attention.items_of(feed.name, lambda: feed.snapshot()["items"])
    return feed


def feeds():
    """Every feed, in the order they were registered."""
    return list(_feeds)


def get(name):
    return next((f for f in _feeds if f.name == name), None)


def generic():
    """The names of the feeds in the common item format."""
    return [f.name for f in _feeds if f.generic]


def start_all():
    for f in _feeds:
        f.start()


def refresh_all():
    for f in _feeds:
        f.refresh_soon()


def errors_of(f, snap):
    """#610, #830: a feed's errors as of its last read, in one place: its crash (the read raised) and its snapshot's."""
    return ([f.crash] if f.crash else []) + list((snap or {}).get("errors") or [])


def status(since=None):
    """{name: {enabled, errors, polled, began}} of every feed; with since (a time), also fresh: whether its last finished
    read began after it, so read with the config saved then (CFG-22)."""
    out = {}
    for f in _feeds:
        snap = f.snapshot()
        out[f.name] = {"enabled": f.enabled(), "errors": errors_of(f, snap), "polled": snap.get("ts"), "began": f.began,
                       "failing": f.failing}
        if since is not None:
            out[f.name]["fresh"] = f.began >= float(since)
    return out
