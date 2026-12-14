"""Whose build it is and whether it waits for me (docs/rules.md CI-4..CI-8), the
same for every CI: the adapters give facts in the common form (mycenter/sources/ci), these functions decide."""
import fnmatch, re
from typing import Iterable, List, Optional


def me_names(login: str, emails: Iterable[str] = ()) -> set:
    """CI-4: the names a CI may give me: its login, and my mail addresses and their local parts (a commit's user name
    is one of them, by how the CI is set)."""
    names = {login.lower()} if login else set()
    for m in emails or ():
        m = (m or "").strip().lower()
        if m:
            names |= {m, m.split("@")[0]}
    return names


def shared(build: dict, patterns: Iterable[str] = ()) -> bool:
    """A shared branch: the repository's default one, or one the connection's shared_branches names (globs)."""
    return bool(build.get("default_branch")) or any(fnmatch.fnmatch(build.get("branch") or "", p) for p in patterns or ())


def mine(build: dict, me: set, my_branches: Iterable[str] = (), patterns: Iterable[str] = ()) -> Optional[str]:
    """CI-5: why the build is mine, or None: "started" (I started it), "branch" (a branch of one of my sessions),
    "commit" (its head change is mine: on a person's branch that is enough; on a shared branch it is my merge)."""
    if (build.get("started_by") or "").lower() in me and build.get("started_by"):
        return "started"
    if not shared(build, patterns) and build.get("branch") in set(my_branches or ()):
        return "branch"
    if any((a or "").lower() in me for a in build.get("authors") or []):
        return "commit"
    return None


def verdict(build: dict, me: set, my_branches: Iterable[str] = (), patterns: Iterable[str] = ()) -> dict:
    """CI-6, CI-7, CI-8: {"turn": "mine" | "machine" | "nobody", "why": mine()'s reason, "reasons": [...]}.

    A failed build of mine waits for me on a person's branch always; on a shared branch only when the previous build of
    its configuration there passed, or there was none (a red branch before me is not mine to fix). A queued or running
    one waits for the machine. A build that waits for a decision I can make waits for me (CI-7), its why "decide" when
    it is not mine otherwise; one that waits for another's decision is not mine. Anything else asks nothing."""
    why = mine(build, me, my_branches, patterns)
    st = build.get("state")
    if st == "decide":  # CI-7: a decision I can make waits for me, whoever's build it is; another's decision is not mine
        d = build.get("decision") or {}
        if d.get("can"):
            return {"turn": "mine", "why": why or "decide",
                    "reasons": [{"code": "ci_input" if d.get("kind") == "input" else "ci_decide", "who": [build.get("conf_name") or build.get("conf")], "what": d.get("what") or ""}]}
        return {"turn": "machine", "why": why, "reasons": [{"code": "ci_waits_other"}]}
    if st in ("queued", "running"):
        return {"turn": "machine", "why": why, "reasons": [{"code": "ci_running"}]}
    if not why or st != "failed":
        return {"turn": "nobody", "why": why, "reasons": []}
    if shared(build, patterns) and build.get("prev") not in (None, "passed"):
        return {"turn": "nobody", "why": why, "reasons": [{"code": "ci_red_before"}]}
    return {"turn": "mine", "why": why, "reasons": [{"code": "ci_failed", "who": [build.get("conf_name") or build.get("conf")]}]}


def latest(builds: List[dict]) -> List[dict]:
    """The newest build of each configuration on each branch (by the CI's id order within a connection); its prev is the
    one before it when both were read and it has none yet."""
    by: dict = {}
    for b in builds:
        by.setdefault((b.get("conn"), b.get("conf"), b.get("branch")), []).append(b)
    out = []
    for group in by.values():
        seen, uniq = set(), []
        for b in group:
            if b["id"] not in seen:
                seen.add(b["id"])
                uniq.append(b)
        uniq.sort(key=lambda b: _num(b["id"]), reverse=True)
        top = dict(uniq[0])
        if top.get("prev") is None and len(uniq) > 1:
            top["prev"] = uniq[1]["state"]
        out.append(top)
    return out


def _num(v) -> float:
    """A build id's order: the id itself, or the number at its end (Jenkins: "<job>#<branch>#<number>")."""
    try:
        return float(v)
    except (TypeError, ValueError):
        m = re.search(r"(\d+)$", str(v or ""))
        return float(m[1]) if m else 0.0
