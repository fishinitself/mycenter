"""TEAMS-6 (#420): a reply to a Teams chat or channel thread on the Radar, sent as me only when I click Send in a dialog
of the operating system that shows where it goes and the exact text. The board's API is open to every program that
reads its token, a session's model among them, so the page's own confirmation would not be mine; the system's dialog
is. No dialog that can be shown, no sending. Teams off (TEAMS-7) sends nothing and shows no dialog."""
import os, re, subprocess, sys, threading, urllib.parse

from ..services import connections
from ..settings import i18n
from ..sources import teams

MAX = 4000  # characters a reply may have
WAIT = 120  # seconds the dialog waits for a click
_one = threading.Lock()  # one dialog at a time

MAC = ['on run argv', 'activate', 'set r to display dialog (item 2 of argv) with title (item 1 of argv) buttons {"Cancel", "Send"} '
       'default button "Cancel" cancel button "Cancel" with icon caution giving up after ' + str(WAIT),
       'if gave up of r then return "no"', 'return button returned of r', 'end run']
WIN = ("Add-Type -AssemblyName System.Windows.Forms; $r = [System.Windows.Forms.MessageBox]::Show($env:MC_TEXT, $env:MC_TITLE, "
       "'OKCancel', 'Warning', 'Button2'); if ($r -eq 'OK') { 'Send' } else { 'no' }")


def command(title, text):
    """The command that asks me, with the title and the text as arguments or variables, never inside the script."""
    if sys.platform == "darwin":
        return [x for line in MAC for x in ("-e", line)], {}
    if os.name == "nt":
        return ["powershell", "-NoProfile", "-Command", WIN], {"MC_TITLE": title, "MC_TEXT": text}
    return ["zenity", "--question", "--title", title, "--text", text, "--ok-label", "Send", "--cancel-label", "Cancel",
            "--no-markup", "--default-cancel", "--timeout", str(WAIT)], {}


def ask(title, text):
    """True only when I clicked Send in the system's dialog; no dialog that can be shown: False."""
    cmd, env = command(title, text)
    if sys.platform == "darwin":
        cmd = ["osascript", *cmd, "--", title, text]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=WAIT + 15, env={**os.environ, **env})
    except (OSError, subprocess.TimeoutExpired):
        return False
    if sys.platform == "darwin" or os.name == "nt":
        return r.returncode == 0 and r.stdout.strip() == "Send"
    return r.returncode == 0  # zenity: 0 is the OK button (Send), 1 Cancel, 5 the timeout


def _confirmed(text):
    """The text as it is sent (#758): blank lines before it and spaces after it go; the first line's indent stays."""
    return re.sub(r"^(?:[ \t]*\r?\n)+", "", (text or "").rstrip())


def _target(to):
    q = lambda s: urllib.parse.quote(str(s), safe="")
    if to.get("chat"):
        return f"/chats/{q(to['chat'])}/messages"
    if to.get("team") and to.get("channel") and to.get("thread"):
        return f"/teams/{q(to['team'])}/channels/{q(to['channel'])}/messages/{q(to['thread'])}/replies"
    return None


def send(item_id, text):
    """Send `text` to the chat or thread of the Teams item `item_id` (one on the Radar now) once I confirm it."""
    text = _confirmed(text)
    if not text:
        raise i18n.UserError("ts_empty")
    if len(text) > MAX:
        raise i18n.UserError("ts_long", n=MAX)
    item = next((i for i in teams.snapshot()["items"] if i.get("id") == item_id), None)
    path = _target(item.get("to") or {}) if item else None
    if not path:
        raise i18n.UserError("ts_gone")
    conf = next((c for k, c in enumerate(teams.instances()) if k == item.get("inst")), None)
    if not conf:
        raise i18n.UserError("ts_gone")
    connections.teams.gate()  # TEAMS-7: off, no dialog and nothing sent
    if not conf.get("send"):
        raise i18n.UserError("ts_off")  # #503: replies off, the sign-in has no send permission: no dialog
    if not _one.acquire(blocking=False):
        raise i18n.UserError("ts_busy")
    try:
        if not ask("MY CENTER → Teams: " + (item.get("where") or ""), text):
            return {"sent": False}
        connections.teams.post(conf, path, connections.teams.message(text))
    finally:
        _one.release()
    teams.refresh_soon()
    return {"sent": True}


def _writer(inst):
    """TEAMS-13 (#509): the sign-in that may start chats: New chats on; off, no lookup, no dialog."""
    conf = next((c for k, c in enumerate(teams.instances()) if k == inst), None)
    if not conf:
        raise i18n.UserError("ts_gone")
    connections.teams.gate()  # TEAMS-7
    if not conf.get("new_chats"):
        raise i18n.UserError("ts_off_new")
    return conf


def writers():
    """The sign-ins with New chats on: [{inst, name}]."""
    return teams.writers()


def people(inst, q):
    """People to write to, from the organization's directory (TEAMS-13)."""
    return {"people": connections.teams.people(_writer(inst), q)}


def write(inst, uid, text):
    """A message to a person, in our one-to-one chat (Teams gives the one there is, or starts it), sent once I click Send
    in the system's dialog that names the person as the directory knows them, with the exact text (TEAMS-6, TEAMS-13).
    The chat is created only after that click."""
    text = _confirmed(text)
    if not text:
        raise i18n.UserError("ts_empty")
    if len(text) > MAX:
        raise i18n.UserError("ts_long", n=MAX)
    conf = _writer(inst)
    who = connections.teams.person(conf, uid)
    if not re.fullmatch(r"[\w-]{1,64}", str(who.get("id") or "")):
        raise i18n.UserError("ts_nobody")
    if not _one.acquire(blocking=False):
        raise i18n.UserError("ts_busy")
    try:
        label = who["name"] + (f" <{who['mail']}>" if who["mail"] else "")
        if not ask("MY CENTER → Teams: " + label, text):
            return {"sent": False}
        me = connections.teams.get(conf, "/me?$select=id").get("id")
        bind = lambda u: {"@odata.type": "#microsoft.graph.aadUserConversationMember", "roles": ["owner"],
                          "user@odata.bind": f"{connections.teams.graph()}/users('{u}')"}
        chat = connections.teams.post(conf, "/chats", {"chatType": "oneOnOne", "members": [bind(me), bind(who["id"])]})
        if not chat.get("id"):
            raise i18n.UserError("ts_nobody")
        connections.teams.post(conf, _target({"chat": chat["id"]}), connections.teams.message(text))
    finally:
        _one.release()
    teams.refresh_soon()
    return {"sent": True, "to": label}
