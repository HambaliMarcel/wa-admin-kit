"""The leads page: a small local web server over the wa-admin plugin's leads.db.

    python server.py                       # http://127.0.0.1:8750
    python server.py --host 0.0.0.0        # reachable from the LAN / tailnet; needs WA_ADMIN_TOKEN

WA_ADMIN_TOKEN, when set, is required on every request: "Authorization: Bearer <token>" for the API, a login form
(cookie) for the page. Any --host other than loopback refuses to start without it. Requests are answered only when
their Host is a loopback name, the --host address, the host of page_url (business.yaml), or one given with
--allow-host or WA_ADMIN_HOSTS (comma separated). WA_ADMIN_HOME must point at the admin profile folder
(business.yaml + leads.db), see SETUP.md.
"""
import argparse
import gzip
import hmac
import ipaddress
import json
import os
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, urlsplit

import leads_api

HERE = Path(__file__).resolve().parent
POSTS = {"/api/leads/settings": leads_api.save_settings, "/api/leads/lead": leads_api.update_lead,
         "/api/leads/send": leads_api.send_owner, "/api/leads/booking": leads_api.booking}
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
MAX_BODY = 20000
COOKIE = "wa_admin"
HEADERS = {"Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                      "connect-src 'self'; img-src 'self' data:; form-action 'self'; base-uri 'none'; "
                                      "frame-ancestors 'none'",
           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}
LOGIN = """<!doctype html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Masuk</title><style>body{font:16px system-ui,sans-serif;max-width:320px;margin:15vh auto;padding:0 16px}
input,button{font:inherit;width:100%;box-sizing:border-box;padding:8px;margin-top:8px}</style></head>
<body><form method="post" action="/login"><label for="t">Token halaman leads</label>
<input type="password" id="t" name="token" autocomplete="current-password" required autofocus>
<button type="submit">Masuk</button></form></body></html>"""


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same(a, b):
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def _session(token):
    """The cookie's value: proves the token was entered without storing the token itself in the browser."""
    return hmac.new(token.encode(), b"wa-admin page", "sha256").hexdigest()


class Handler(BaseHTTPRequestHandler):
    timeout = 30                                     # a client that stops sending must not hold its thread

    def log_message(self, *a):
        pass

    def end_headers(self):                           # here so that error pages get them too
        for k, v in HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def _send(self, body, ctype, cache="no-store", status=200):
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "") and len(body) > 1024
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(status)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        self._send(json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _login_form(self, status=200):
        self._send(LOGIN.encode(), "text/html; charset=utf-8", status=status)

    def _host_ok(self):
        try:
            name = urlsplit("//" + (self.headers.get("Host") or "")).hostname
        except ValueError:
            return False
        return name in self.server.hosts

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if origin is None:                           # not a browser
            return True
        u = urlsplit(origin)
        return u.scheme in ("http", "https") and u.netloc.lower() == (self.headers.get("Host") or "").lower()

    def _authorised(self):
        token = self.server.token
        if not token:
            return True
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer ") and _same(auth[7:].strip(), token):
            return True
        try:
            c = SimpleCookie(self.headers.get("Cookie") or "").get(COOKIE)
        except CookieError:
            return False
        return c is not None and _same(c.value, _session(token))

    def do_GET(self):
        if not self._host_ok():
            self.send_error(403); return
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        page = u.path in ("/", "/index.html")
        if not self._authorised():
            self._login_form() if page else self.send_error(401)
        elif page:
            self._send((HERE / "index.html").read_bytes(), "text/html; charset=utf-8", "no-cache")
        elif u.path == "/api/leads":
            self._json(leads_api.overview())
        elif u.path == "/api/leads/rev":             # cheap "did anything change?" for the page's polling
            self._json({"rev": leads_api.revision()})
        elif u.path == "/api/leads/lead":
            d = leads_api.lead(qs.get("jid", [""])[0])
            self._json(d) if d is not None else self.send_error(404)
        else:
            self.send_error(404)

    def do_POST(self):
        if not self._host_ok():
            self.send_error(403); return
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:                                    # read(-1) would wait for the client to hang up
            self.send_error(400); return
        if n > MAX_BODY:
            self.send_error(413); return
        try:
            raw = self.rfile.read(n)
        except OSError:
            self.send_error(400); return
        path = urlparse(self.path).path
        if path == "/login":
            self._login(raw); return
        if not self._origin_ok():
            self.send_error(403); return
        if not self._authorised():
            self.send_error(401); return
        fn = POSTS.get(path)
        if not fn:
            self.send_error(404); return
        # a custom header forces a CORS preflight this server never answers, so another site open in the browser
        # can't make the bot message people through these endpoints
        if self.headers.get("X-WA-Admin") != "1":
            self.send_error(403); return
        try:
            body = json.loads(raw or b"{}")
        except (ValueError, RecursionError):
            self.send_error(400); return
        r = fn(body) if isinstance(body, dict) else None
        self._json(r) if r is not None else self.send_error(400)

    def _login(self, raw):
        # a form post from a no-referrer page carries "Origin: null"; the token itself is the proof here
        if self.headers.get("Origin") != "null" and not self._origin_ok():
            self.send_error(403); return
        token = self.server.token
        given = parse_qs(raw.decode("utf-8", "replace")).get("token", [""])[0]
        if not token or not _same(given, token):
            self._login_form(401); return
        self.send_response(303)
        self.send_header("Location", "/")
        self.send_header("Set-Cookie", f"{COOKIE}={_session(token)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000")
        self.send_header("Content-Length", "0")
        self.end_headers()


def make_server(host, port, token="", allow=()):
    if not token and not is_loopback(host):
        raise ValueError("WA_ADMIN_TOKEN must be set to listen on anything but loopback")
    srv = ThreadingHTTPServer((host, port), Handler)
    page = urlsplit(str(leads_api.BIZ.get("page_url") or "")).hostname
    srv.token = token
    srv.hosts = LOOPBACK | {h.strip().lower().strip("[]") for h in (host, page, *allow) if h and h.strip()} - {"0.0.0.0", "::"}
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8750)
    ap.add_argument("--allow-host", action="append", default=[], help="another Host name to answer to (repeatable)")
    a = ap.parse_args()
    try:
        srv = make_server(a.host, a.port, os.environ.get("WA_ADMIN_TOKEN", "").strip(),
                          a.allow_host + os.environ.get("WA_ADMIN_HOSTS", "").split(","))
    except ValueError as e:
        raise SystemExit(str(e))
    print(f"leads page on http://{a.host}:{a.port}  (data: {leads_api.DB})")
    srv.serve_forever()
