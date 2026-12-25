"""The leads page: a small local web server over the wa-admin plugin's leads.db.

    python server.py                       # http://127.0.0.1:8750
    python server.py --host 0.0.0.0        # reachable from the LAN / tailnet; needs WA_ADMIN_TOKEN

/api/leads/bookings.ics is the owners' bookings as a calendar feed. Calendar services can't log in, so with a token
it takes a key derived from it (?key=, shown in /api/leads); without a token it answers on loopback only.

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
import time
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
MIN_TOKEN = 16
# The page's own files. They hold nothing private, and the login form needs the first two.
FILES = {"/app.css": "text/css; charset=utf-8", "/geist.woff2": "font/woff2", "/app.js": "text/javascript; charset=utf-8"}
HEADERS = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                                      "connect-src 'self'; img-src 'self' data:; form-action 'self'; base-uri 'none'; "
                                      "frame-ancestors 'none'",
           "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY"}
LOGIN = """<!doctype html>
<html lang="id"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark"><title>Masuk</title><link rel="stylesheet" href="/app.css"></head>
<body class="login"><form class="sheet" method="post" action="/login"><h1>Halaman leads</h1><label for="t">Token</label>
<input type="password" id="t" name="token" autocomplete="current-password" required autofocus>%s
<button class="btn solid" type="submit">Masuk</button></form></body></html>"""
WRONG = '<p class="error" role="alert">Tokennya salah.</p>'


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same(a, b):
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def feed_key(token):
    return hmac.new(token.encode(), b"wa-admin bookings", "sha256").hexdigest()[:32]


def _days(qs, default=None):
    """The ?days= of a query: 1 to 3650, or None when it is not that."""
    value = qs.get("days", [""])[0]
    if not value:
        return default
    return int(value) if value.isdecimal() and len(value) <= 4 and 0 < int(value) <= 3650 else None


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

    def _send(self, body, ctype, cache="no-store", status=200, headers=()):
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "") and len(body) > 1024
        if gz:
            body = gzip.compress(body, 5)
        self.send_response(status)
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        if obj is None:                              # the request made no sense
            self.send_error(400); return
        self._send(json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def _feed(self, key):
        token = self.server.token
        if token:
            if not (_same(key, feed_key(token)) or self._authorised()):
                self.send_error(401); return
        elif not (is_loopback(self.client_address[0]) and is_loopback(self._host_name())):
            self.send_error(403); return
        self._send(leads_api.bookings_feed(), "text/calendar; charset=utf-8")

    def _download(self, body, ctype, filename):
        if body is None:
            self.send_error(400); return
        self._send(body, ctype, headers=[("Content-Disposition", f'attachment; filename="{filename}"')])

    def _login_form(self, status=200, note=""):
        self._send((LOGIN % note).encode(), "text/html; charset=utf-8", status=status)

    def _host_name(self):
        try:
            return urlsplit("//" + (self.headers.get("Host") or "")).hostname or ""
        except ValueError:
            return ""

    def _host_ok(self):
        return self._host_name() in self.server.hosts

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
        if u.path == "/api/leads/bookings.ics":
            self._feed(qs.get("key", [""])[0])
        elif u.path in FILES:
            self._send((HERE / u.path[1:]).read_bytes(), FILES[u.path], "no-cache")
        elif not self._authorised():
            self._login_form() if page else self.send_error(401)
        elif page:
            self._send((HERE / "index.html").read_bytes(), "text/html; charset=utf-8", "no-cache")
        elif u.path == "/api/leads":
            key = f"?key={feed_key(self.server.token)}" if self.server.token else ""
            self._json({**leads_api.overview(), "feed": "/api/leads/bookings.ics" + key})
        elif u.path == "/api/leads/stats":
            days = _days(qs, 30)
            self._json(leads_api.stats(min(days, 366)) if days else None)
        elif u.path == "/api/leads/search":
            self._json(leads_api.search(qs.get("q", [""])[0]))
        elif u.path == "/api/leads/export.csv":
            days = _days(qs, 0)
            body = None if days is None else leads_api.export_csv(days, qs.get("stage", [""])[0], qs.get("status", [""])[0])
            self._download(body, "text/csv; charset=utf-8", f"leads-{leads_api._date(time.time())}.csv")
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
        self._json(fn(body) if isinstance(body, dict) else None)

    def _login(self, raw):
        # a form post from a no-referrer page carries "Origin: null"; the token itself is the proof here
        if self.headers.get("Origin") != "null" and not self._origin_ok():
            self.send_error(403); return
        token = self.server.token
        given = parse_qs(raw.decode("utf-8", "replace")).get("token", [""])[0]
        if not token or not _same(given, token):
            self._login_form(401, WRONG); return
        self.send_response(303)
        self.send_header("Location", "/")
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""      # behind an https tunnel
        self.send_header("Set-Cookie", f"{COOKIE}={_session(token)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000{secure}")
        self.send_header("Content-Length", "0")
        self.end_headers()


def make_server(host, port, token="", allow=()):
    if not token and not is_loopback(host):
        raise ValueError("WA_ADMIN_TOKEN must be set to listen on anything but loopback")
    if token and len(token) < MIN_TOKEN:
        raise ValueError(f"WA_ADMIN_TOKEN must have at least {MIN_TOKEN} characters")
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
    for problem in leads_api.PROBLEMS:
        print(f"business.yaml: {problem}")
    print(f"leads page on http://{a.host}:{a.port}  (data: {leads_api.DB})")
    srv.serve_forever()
