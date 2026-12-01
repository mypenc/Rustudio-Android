#!/usr/bin/env python3
"""Tiny Roblox proxy for the RusTudio web build. Run it on a phone/PC you own (Termux is fine).

The web page can't call Roblox directly (no CORS headers) and can't set a Cookie header. This
server does both for it, but only for:
  * requests from ALLOWED_ORIGIN (default https://mypenc.github.io), and
  * carrying the secret X-Proxy-Token, and
  * targets that are *.roblox.com / *.rbxcdn.com.
The .ROBLOSECURITY cookie stays in ~/.roblosecurity on this machine; the page never sees it.

  python3 rbx_proxy.py            # listens on 127.0.0.1:8787, prints the token
Usage by the page:  <proxy-url>/https://users.roblox.com/v1/users/authenticated  (method/body preserved)
"""
import os, secrets, ssl, sys, threading, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "https://mypenc.github.io")
ALLOWED_SUFFIXES = (".roblox.com", ".rbxcdn.com")
HOME = os.path.expanduser("~")
COOKIE_FILE = os.environ.get("ROBLOSECURITY_FILE", os.path.join(HOME, ".roblosecurity"))
TOKEN_FILE = os.environ.get("PROXY_TOKEN_FILE", os.path.join(HOME, ".rbx_proxy_token"))
PORT = int(os.environ.get("PORT", "8787"))

def load_token():
    if os.environ.get("PROXY_TOKEN"):
        return os.environ["PROXY_TOKEN"]
    try:
        return open(TOKEN_FILE).read().strip()
    except OSError:
        t = secrets.token_urlsafe(24)
        with open(TOKEN_FILE, "w") as f:
            f.write(t)
        os.chmod(TOKEN_FILE, 0o600)
        return t

TOKEN = load_token()

def cookie():
    try:
        return open(COOKIE_FILE).read().strip()
    except OSError:
        return ""

def host_ok(host):
    host = (host or "").lower().rstrip(".")
    return any(host.endswith(s) for s in ALLOWED_SUFFIXES)

FORWARD_REQ = {"content-type", "accept", "x-csrf-token", "user-agent", "accept-language"}
DROP_RESP = {"transfer-encoding", "connection", "content-encoding", "content-length", "set-cookie", "keep-alive"}

class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "rbx-proxy"

    def log_message(self, fmt, *a):  # never log URLs/headers: they can carry ids
        pass

    def _cors(self):
        o = self.headers.get("Origin", "")
        if o == ALLOWED_ORIGIN:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "content-type, x-csrf-token, x-proxy-token, accept")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS")
            self.send_header("Access-Control-Expose-Headers", "x-csrf-token, content-type, location")
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Max-Age", "600")

    def _reply(self, code, body=b"", ctype="text/plain", extra=()):
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self):
        if self.headers.get("Origin", "") != ALLOWED_ORIGIN:
            return self._reply(403, b"origin not allowed")
        self._reply(204)

    def _proxy(self):
        if self.headers.get("Origin", "") != ALLOWED_ORIGIN:
            return self._reply(403, b"origin not allowed")
        if not secrets.compare_digest(self.headers.get("X-Proxy-Token", ""), TOKEN):
            return self._reply(401, b"bad or missing X-Proxy-Token")
        target = urllib.parse.unquote(self.path[1:]) if self.path.startswith("/http") else ""
        u = urllib.parse.urlsplit(target)
        if u.scheme != "https" or not host_ok(u.hostname):
            return self._reply(403, b"target must be https://*.roblox.com or *.rbxcdn.com")
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else None
        req = urllib.request.Request(target, data=body, method=self.command)
        for k, v in self.headers.items():
            if k.lower() in FORWARD_REQ:
                req.add_header(k, v)
        c = cookie()
        if c and (u.hostname or "").endswith(".roblox.com"):
            req.add_header("Cookie", ".ROBLOSECURITY=" + c)
        try:
            resp = urllib.request.urlopen(req, timeout=30, context=ssl.create_default_context())
        except urllib.error.HTTPError as e:   # 3xx-5xx still carry a useful body/headers (e.g. 403 + CSRF token)
            resp = e
        except Exception as e:
            return self._reply(502, f"upstream error: {type(e).__name__}".encode())
        data = resp.read()
        hdrs = [(k, v) for k, v in resp.headers.items() if k.lower() not in DROP_RESP]
        self.send_response(resp.status if hasattr(resp, "status") else resp.code)
        self._cors()
        for k, v in hdrs:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _proxy

if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"rbx-proxy listening on http://127.0.0.1:{PORT}")
    print(f"allowed origin : {ALLOWED_ORIGIN}")
    print(f"proxy token    : {TOKEN}   (paste this into RusTudio's proxy settings)")
    print(f"cookie file    : {COOKIE_FILE} ({'found' if cookie() else 'MISSING - create it with your .ROBLOSECURITY value'})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
