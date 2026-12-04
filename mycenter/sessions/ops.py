"""Progress of a slow session operation (a new session, opening, forking, closing): the page names the operation (the
request's "op"), the server records the steps it goes through (reading the issue, fetching, the worktree, the terminal),
and the page polls GET /api/ops to show them on a placeholder card until the session is live, or gone."""
import threading, time

_ops: dict = {}
_lock, _local = threading.Lock(), threading.local()
KEEP = 600  # seconds an operation's steps stay readable


def begin(op):
    """This request works for the page's operation op (None: no operation)."""
    _local.op = op if isinstance(op, str) and 0 < len(op) <= 40 else None
    if _local.op:
        with _lock:
            _ops[_local.op] = {"steps": [], "started": time.time()}


def step(code):
    """The request's operation reached a step ("jira", "fetch", "worktree", "terminal")."""
    op = getattr(_local, "op", None)
    if op:
        with _lock:
            if op in _ops:
                _ops[op]["steps"].append({"code": code, "t": time.time()})


def end():
    _local.op = None


def snapshot():
    now = time.time()
    with _lock:
        for k in [k for k, v in _ops.items() if now - v["started"] > KEEP]:
            _ops.pop(k)
        return {k: {"steps": [dict(s) for s in v["steps"]]} for k, v in _ops.items()}
