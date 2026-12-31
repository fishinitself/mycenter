"""The Exchange connection (ARCH-4, SRC-1): the one way to that service."""
import html, os, re, subprocess, tempfile
from mycenter.settings import config
from .base import Connection


class Exchange(Connection):
    """Exchange Web Services. Requests go through curl (it speaks NTLM); the credentials reach curl through its config
    on stdin, never the command line."""
    kind = "exchange"

    def call(self, body, timeout=60, conf=None):
        s = conf or config.source("exchange") or {}
        user, pw = config.creds(s)
        q = lambda v: v.replace("\\", "\\\\").replace('"', '\\"')
        curl_conf = f'user = "{q(user)}:{q(pw)}"\n'
        fd, path = tempfile.mkstemp(dir=config.DATA, prefix="ews-", suffix=".xml")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(EWS_ENV.format(body))
            args = ["curl", "-s", "-m", str(timeout), "-K", "-", "-H", "Content-Type: text/xml; charset=utf-8",
                    "--data-binary", "@" + path, s["ews_url"]]
            if (s.get("auth") or "ntlm") == "ntlm":
                args.insert(1, "--ntlm")
            r = subprocess.run(args, input=curl_conf, capture_output=True, text=True, timeout=timeout + 10)
        finally:
            os.unlink(path)
        out = r.stdout
        if r.returncode or "ResponseClass=\"Error\"" in out or not out.strip():
            msg = re.search(r"<m:MessageText>(.*?)<", out)
            raise RuntimeError("EWS: " + (html.unescape(msg.group(1)) if msg else (r.stderr.strip() or f"HTTP error, curl {r.returncode}"))[:200])
        return out

    def check(self, conf):
        from mycenter.services import exchange
        out = self.call('<m:GetFolder><m:FolderShape><t:BaseShape>Default</t:BaseShape></m:FolderShape><m:FolderIds>'
                        '<t:DistinguishedFolderId Id="calendar"/></m:FolderIds></m:GetFolder>', timeout=30, conf=conf)
        return {"ok": True, "detail": "EWS: " + (exchange.field(out, "DisplayName") or "ok")}


EWS_ENV = ('<?xml version="1.0" encoding="utf-8"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" '
       'xmlns:t="http://schemas.microsoft.com/exchange/services/2006/types" '
       'xmlns:m="http://schemas.microsoft.com/exchange/services/2006/messages">'
       '<soap:Header><t:RequestServerVersion Version="Exchange2013"/></soap:Header><soap:Body>{}</soap:Body></soap:Envelope>')
