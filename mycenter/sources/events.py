"""What changed in an object between two polls, by one diff for every source (docs/rules.md SRC-6). A source declares
its object's fingerprint as fields of four kinds; the diff gives one change per field that moved, in the declared
order, and the source names those changes as its events."""

VALUE, MORE, ADDED, BECAME = "value", "more", "added", "became"


def changes(old, new, spec):
    """spec: {field: kind}: VALUE (any change: was, now), MORE (a count grew: n), ADDED (members of a set that came: one
    change each, who), BECAME (turned true). -> [{"field", ...}]; none on the first poll (old is None)."""
    if old is None:
        return []
    out = []
    for f, kind in spec.items():
        a, b = old.get(f), new.get(f)
        if kind == VALUE and a != b:
            out.append({"field": f, "was": a, "now": b})
        elif kind == MORE and (b or 0) > (a or 0):
            out.append({"field": f, "n": (b or 0) - (a or 0)})
        elif kind == ADDED:
            out += [{"field": f, "who": x} for x in sorted(set(b or []) - set(a or []))]
        elif kind == BECAME and b and not a:
            out.append({"field": f})
    return out
