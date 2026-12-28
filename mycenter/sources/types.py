"""#626 (epic #627): what an object the board gives is, decided once in the model: its `type` (pr, issue, mail, chat,
build, meeting, item) and its relations (`refs`). A task key in a pull request's title is a relation, never the
object's identity. Views take their menu, icon and open word from the type (the page's objectOf), never from fields."""
import re

TYPES = ("pr", "issue", "mail", "chat", "build", "meeting", "item")
KEY = re.compile(r"(?<![A-Za-z0-9-])([A-Z][A-Z0-9]{1,9}-\d+)(?![0-9])")


def type_of(it):
    """An item's type from what its source says it is (its source and its URL), never from its key."""
    src, url, iid = it.get("src") or "", it.get("url") or "", str(it.get("id") or "")
    if src == "bitbucket":
        return "pr"
    if src == "gitlab":
        return "pr" if "/merge_requests/" in url else "issue"
    if src == "github":
        return "item" if iid.startswith("ghp:") and it.get("key") == "draft" else "pr" if "/pull/" in url else "issue"
    if src in ("jira", "linear"):
        return "issue"
    if src in ("slack", "teams"):
        return "chat"
    return "item"


def refs_of(it, typ):
    """The tasks a pull request names in its title: [{type: "issue", key}], its own key left out."""
    if typ != "pr":
        return []
    own = it.get("key") or ""
    seen = []
    for k in KEY.findall(it.get("title") or ""):
        if k != own and k not in seen:
            seen.append(k)
    return [{"type": "issue", "key": k} for k in seen]


def typed(it):
    """The item with its type and relations."""
    t = type_of(it)
    return {**it, "type": t, "refs": refs_of(it, t)}
