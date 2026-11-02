"""The leads page: a small local web server over the wa-admin plugin's leads.db.

    python server.py                       # http://127.0.0.1:8750
    python server.py --host 0.0.0.0        # reachable from the LAN / tailnet - only on a network you trust

There is no login. Keep it on 127.0.0.1, or put it behind Tailscale (or another private network) to open it from a
phone. WA_ADMIN_HOME must point at the admin profile folder (business.yaml + leads.db), see SETUP.md.
"""
import argparse
import gzip
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import leads_api

HERE = Path(__file__).resolve().parent
POSTS = {"/api/leads/settings": leads_api.save_settings, "/api/leads/lead": leads_api.update_lead,
         "/api/leads/send": leads_api.send_owner, "/api/leads/booking": leads_api.booking}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype, cache="no-store"):
        if "gzip" in (self.headers.get("Accept-Encoding") or "") and len(body) > 1024:
            body = gzip.compress(body, 5)
            self.send_response(200)
            self.send_header("Content-Encoding", "gzip")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        self._send(json.dumps(obj, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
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
        u = urlparse(self.path)
        fn = POSTS.get(u.path)
        if not fn:
            self.send_error(404); return
        # a custom header forces a CORS preflight this server never answers, so another site open in the browser
        # can't make the bot message people through these endpoints
        if self.headers.get("X-WA-Admin") != "1":
            self.send_error(403); return
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
        except ValueError:
            self.send_error(400); return
        r = fn(body) if isinstance(body, dict) else None
        self._json(r) if r is not None else self.send_error(400)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8750)
    a = ap.parse_args()
    print(f"leads page on http://{a.host}:{a.port}  (data: {leads_api.DB})")
    ThreadingHTTPServer((a.host, a.port), Handler).serve_forever()
