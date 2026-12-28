#!/usr/bin/env python3
"""#614: every row of the spec's gap table (docs/rules.md, "## Gaps") names the open issue that tracks it, in its
last column. A row whose issue is closed is a gap the code has closed: take the row off and name it in the closed list.
Run in CI with `gh` (GH_TOKEN); `python3 bin/check_gaps.py` prints the stale rows and exits 1 if there are any."""
import json
import os
import re
import subprocess
import sys

RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "rules.md")
REPO = "fishinitself/mycenter"


def rows(text):
    """[(gap, issue number or None)] of the gap table."""
    gaps = text.split("## Gaps", 1)[1]
    out = []
    for line in gaps.splitlines():
        m = re.match(r"^\| (G\d+) \|", line)
        if m:
            last = re.search(r"\| #(\d+) \|\s*$", line)
            out.append((m.group(1), int(last.group(1)) if last else None))
    return out


def stale(text, state_of):
    """The rows that fail: no tracking issue, or a closed one. state_of(n) -> "OPEN" | "CLOSED"."""
    bad = []
    for g, n in rows(text):
        if n is None:
            bad.append(f"{g}: no tracking issue in the last column")
        elif state_of(n) != "OPEN":
            bad.append(f"{g}: its issue #{n} is closed: the gap is closed, take the row off")
    return bad


def gh_state(n):
    r = subprocess.run(["gh", "issue", "view", str(n), "-R", REPO, "--json", "state"], capture_output=True, text=True,
                       encoding="utf-8", check=True)
    return json.loads(r.stdout)["state"]


def main():
    with open(RULES, encoding="utf-8") as f:
        bad = stale(f.read(), gh_state)
    for b in bad:
        print(b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
