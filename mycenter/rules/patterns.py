"""Patterns as the user writes them in rules: one string or a list (any of them matches), any case; a pattern that is
not a valid regular expression matches as plain text. Shared by mail rules and attention rules."""
import re


def vals(v):
    """A condition as a list of patterns."""
    return [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and x.strip()]


def rx(ps):
    """The patterns as one regular expression, or None when there are none."""
    parts = []
    for p in vals(ps):
        try:
            re.compile(p)
            parts.append(f"(?:{p})")
        except re.error:
            parts.append(re.escape(p))
    return re.compile("|".join(parts), re.I) if parts else None


def valid(p):
    try:
        re.compile(p)
        return True
    except (re.error, TypeError):
        return False
