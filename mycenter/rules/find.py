"""PANE-9: what a search finds. One rule for every panel: the page's copy is qHit in static/js/board.js (the archive is
searched here, the rest there), and tests/test_find.py checks the two give the same answers.

A query is words, all of which a thing's text must hold. A query that is an issue's key or a pull request (its link,
repo#12, owner/repo#12) names one thing: what names exactly it is found first, ABC-1 before ABC-12; a pull request is
found by either of its names."""
import re

_KEY = re.compile(r"[a-z][a-z0-9]+-\d+")
# GitHub, Bitbucket, GitLab (group/repo/-/merge_requests/7, repo!7), Gitea (owner/repo/pulls/7); the short name last
_PR = (re.compile(r"github\.com/[^/\s]+/([^/\s]+)/pull/(\d+)"), re.compile(r"/repos/([^/\s]+)/pull-requests/(\d+)"),
       re.compile(r"/([^/\s]+)/-/merge_requests/(\d+)"), re.compile(r"/([^/\s]+)/pulls/(\d+)"),
       re.compile(r"(?:[\w.-]+/)?([\w.-]+)[#!](\d+)"))


def exact_of(q):
    """What the query names, as a pattern to look for; None: just words."""
    q = (q or "").strip().lower()
    if _KEY.fullmatch(q):
        return re.compile(r"(?<![a-z0-9])" + q + r"(?!\d)")
    if " " in q:
        return None
    for i, rx in enumerate(_PR):
        m = rx.fullmatch(q) if i == len(_PR) - 1 else rx.search(q)
        if m:
            repo, n = re.escape(m[1]), m[2]
            return re.compile(rf"(?<![\w.-]){repo}(?:#|!|/pull/|/pulls/|/pull-requests/|/-/merge_requests/){n}(?!\d)")
    return None


def hit(q, names, rest=""):
    """0: not found; 1: found by its words; 2: one of its names (keys, pull requests, title) is exactly the query."""
    q = (q or "").strip().lower()
    if not q:
        return 1
    names, rx = names.lower(), exact_of(q)
    if rx and rx.search(names):
        return 2
    hay = names + " " + rest.lower()
    return 1 if all(w in hay for w in q.split()) or (rx and rx.search(hay)) else 0
