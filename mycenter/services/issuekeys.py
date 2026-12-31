"""Issue keys and which Jira they belong to: the project keys each Jira lists (asked once a day), the keys to look
for in text, the instance and the link of a key."""
import json, os, re

from ..settings import config


def projects_by_instance():
    """{instance url: [project keys]} of the configured Jira instances, cached for a day in projects.json."""
    import time
    path = os.path.join(config.DATA, "projects.json")
    urls = sorted(j["url"] for j in config.sources("jira"))
    c = None
    try:
        with config.read_open(path) as f:
            c = json.load(f)
        if c.get("urls") == urls and c.get("by_url") and time.time() - c.get("ts", 0) < 86400:
            return c["by_url"]
    except Exception:
        pass
    by_url = {}
    for j in config.sources("jira"):
        try:
            from . import connections  # it imports the config
            by_url[j["url"]] = sorted({p["key"] for p in connections.jira.get(j, "/rest/api/2/project")})
        except Exception as e:
            print(f"config: cannot list projects of {j['url']}: {e}", flush=True)
            return (c or {}).get("by_url") or {}
    with config.private_open(path) as f:
        json.dump({"urls": urls, "ts": time.time(), "by_url": by_url}, f)
    return by_url


def project_keys():
    """All project keys of the configured Jira instances; [] if unknown."""
    return sorted({k for keys in projects_by_instance().values() for k in keys})


def effective_prefixes():
    """key_prefixes from the config, else the project keys of the configured Jira instances, else [] (any KEY-123)."""
    return config.get()["key_prefixes"] or project_keys()


def ignored():
    """key_ignore: prefixes that are never issue keys, even when a tracker has such a project (a spec's rule ids, PR-7)."""
    return {str(p).strip().upper() for p in config.get().get("key_ignore") or [] if str(p).strip()}


def key_re():
    prefixes, skip = effective_prefixes(), ignored()
    if prefixes:
        keep = [p for p in prefixes if p not in skip]
        return re.compile(r"\b(?:" + "|".join(re.escape(p) for p in keep) + r")-\d{1,6}\b" if keep else r"(?!x)x")
    generic = re.compile(r"\b[A-Z][A-Z0-9]{1,9}-\d{1,6}\b")
    stop = set(config.NOT_KEYS) | skip

    class _Generic:  # the findall() and fullmatch() of a compiled pattern, minus the stop-list
        @staticmethod
        def findall(text):
            return [k for k in generic.findall(text) if k.split("-")[0] not in stop]

        @staticmethod
        def fullmatch(text):
            m = generic.fullmatch(text or "")
            return m if m and m.group(0).split("-")[0] not in stop else None
    return _Generic


def jira_for(key):
    """The Jira instance an issue key belongs to: one that lists its prefix (an explicit override), else the one
    that has the project (from Jira itself), else one marked "*", else the first."""
    prefix = key.split("-")[0]
    insts = config.sources("jira")
    for j in insts:
        if prefix in (j.get("prefixes") or []):
            return j
    owners = projects_by_instance()
    for j in insts:
        if prefix in owners.get(j["url"], []):
            return j
    for j in insts:
        if "*" in (j.get("prefixes") or []):
            return j
    return insts[0] if insts else None


def issue_url(key):
    j = jira_for(key)
    return f"{j['url'].rstrip('/')}/browse/{key}" if j else None


def key_routes():
    """{project key: Jira URL} for the page's links: the keys Jira lists, then the prefixes an instance claims."""
    routes = {}
    for j in config.sources("jira"):
        for k in projects_by_instance().get(j["url"], []):
            routes.setdefault(k, j["url"].rstrip("/"))
        for k in j.get("prefixes") or []:
            if k != "*":
                routes[k] = j["url"].rstrip("/")
    return routes
