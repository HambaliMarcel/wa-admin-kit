"""The leads page over real HTTP, on a free loopback port."""
import http.client
import json
import re
import threading
import unittest
from urllib.parse import urlencode

from support import PROSPECT, Profile, add_lead


class Base(unittest.TestCase):
    token = ""

    def setUp(self):
        self.p = Profile(page_url="http://leads.example.test:8750/")
        self.addCleanup(self.p.close)
        add_lead(self.p.plugin())
        self.web = self.p.web("server")
        self.srv = self.web.make_server("127.0.0.1", 0, self.token)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def request(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        h = {"Host": host or f"127.0.0.1:{self.port}", **(headers or {})}
        if body is not None:
            h.setdefault("Content-Length", str(len(body)))
        for k, v in h.items():
            c.putheader(k, v)
        c.endheaders(body)
        r = c.getresponse()
        return r.status, r.headers, r.read()

    def post(self, body=None, **headers):
        body = json.dumps(body or {"jid": PROSPECT, "status": "paused"}).encode()
        h = {"X-WA-Admin": "1", **{k.replace("_", "-"): v for k, v in headers.items()}}
        return self.request("POST", "/api/leads/lead", body, h)[0]


class Local(Base):
    def test_page_and_api_answer_on_loopback(self):
        status, _, body = self.request("GET", "/api/leads", host=f"localhost:{self.port}")
        self.assertEqual(status, 200)
        ov = json.loads(body)
        self.assertEqual(ov["unit"]["brand"], "NestHaven Arunika")
        self.assertEqual([x["jid"] for x in ov["leads"]], [PROSPECT])
        self.assertEqual(self.post(), 200)

    def test_other_host_names_are_refused(self):
        self.assertEqual(self.request("GET", "/api/leads", host="attacker.example:8750")[0], 403)
        self.assertEqual(self.request("POST", "/api/leads/lead", b"{}", {"X-WA-Admin": "1"}, host="attacker.example")[0], 403)

    def test_host_of_page_url_is_allowed(self):
        self.assertEqual(self.request("GET", "/api/leads", host="leads.example.test:8750")[0], 200)

    def test_origin_is_checked_on_post(self):
        self.assertEqual(self.post(Origin="http://attacker.example"), 403)
        self.assertEqual(self.post(Origin="null"), 403)
        self.assertEqual(self.post(Origin=f"http://127.0.0.1:{self.port}"), 200)

    def test_custom_header_is_still_required(self):
        self.assertEqual(self.request("POST", "/api/leads/lead", b"{}")[0], 403)

    def test_bad_body_sizes(self):
        for length, want in (("-1", 400), ("abc", 400), ("20001", 413)):
            status = self.request("POST", "/api/leads/lead", headers={"X-WA-Admin": "1", "Content-Length": length})[0]
            self.assertEqual(status, want, length)

    def test_security_headers_on_pages_and_errors(self):
        for path in ("/", "/nope"):
            h = self.request("GET", path)[1]
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
            self.assertEqual((h["X-Content-Type-Options"], h["Referrer-Policy"]), ("nosniff", "no-referrer"))

    def test_page_loads_only_its_own_files(self):
        status, headers, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn("unsafe-inline", headers["Content-Security-Policy"])
        self.assertIsNone(re.search(rb"<style|<script>|\sstyle=|\son\w+=", page))         # the policy would block these
        linked = [m.decode() for m in re.findall(rb'(?:src|href)="([^"#]+)"', page) if not m.startswith(b"data:")]
        linked += [m.decode() for m in re.findall(rb"url\((\w[^:)]*)\)", self.request("GET", "/app.css")[2])]
        self.assertEqual(sorted(linked), ["app.css", "app.js", "geist.woff2"])
        for name in linked:
            self.assertEqual(self.request("GET", "/" + name)[0], 200, name)

    def test_every_id_the_script_uses_is_on_the_page(self):
        page, script = (self.request("GET", path)[2].decode() for path in ("/", "/app.js"))
        self.assertLessEqual(set(re.findall(r"\$\('([\w-]+)'\)", script)), set(re.findall(r'id="([\w-]+)"', page)))

    def test_non_numeric_booking_id_is_a_400(self):
        body = json.dumps({"action": "delete", "id": "x"}).encode()
        self.assertEqual(self.request("POST", "/api/leads/booking", body, {"X-WA-Admin": "1"})[0], 400)

    def test_lead_status_update(self):
        api = self.p.web("leads_api")
        self.assertEqual(api.update_lead({"jid": PROSPECT, "status": "won"}), {"ok": True})
        json.dumps(api.overview())

    def test_numbers_export_and_search(self):
        status, _, body = self.request("GET", "/api/leads/stats?days=7")
        self.assertEqual((status, json.loads(body)["days"]), (200, 7))
        status, headers, body = self.request("GET", "/api/leads/export.csv?stage=cold")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/csv; charset=utf-8"))
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(b"Budi", body)
        self.assertEqual(json.loads(self.request("GET", "/api/leads/search?q=bud")[2])["results"][0]["jid"], PROSPECT)
        for bad in ("stats?days=x", "stats?days=0", "export.csv?days=-1", "export.csv?status=gone"):
            self.assertEqual(self.request("GET", "/api/leads/" + bad)[0], 400, bad)

    def test_feed_without_a_token_answers_on_loopback_only(self):
        self.assertEqual(json.loads(self.request("GET", "/api/leads")[2])["feed"], "/api/leads/bookings.ics")
        status, headers, body = self.request("GET", "/api/leads/bookings.ics")
        self.assertEqual((status, headers["Content-Type"]), (200, "text/calendar; charset=utf-8"))
        self.assertTrue(body.startswith(b"BEGIN:VCALENDAR"))
        self.assertEqual(self.request("GET", "/api/leads/bookings.ics", host="leads.example.test:8750")[0], 403)

    def test_open_host_needs_a_token(self):
        for token in ("", "short"):
            with self.assertRaises(ValueError):
                self.web.make_server("0.0.0.0", 0, token)


class WithToken(Base):
    token = "test-token-not-a-secret"

    def login(self, token, origin="null"):
        body = urlencode({"token": token}).encode()
        return self.request("POST", "/login", body, {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"})

    def test_every_request_needs_the_token(self):
        self.assertEqual(self.request("GET", "/api/leads")[0], 401)
        self.assertEqual(self.request("GET", "/api/leads/rev")[0], 401)
        self.assertEqual(self.post(), 401)
        self.assertIn(b'action="/login"', self.request("GET", "/")[2])

    def test_api_takes_a_bearer_header(self):
        self.assertEqual(self.request("GET", "/api/leads", headers={"Authorization": "Bearer " + self.token})[0], 200)
        self.assertEqual(self.request("GET", "/api/leads", headers={"Authorization": "Bearer wrong"})[0], 401)
        self.assertEqual(self.post(Authorization="Bearer " + self.token), 200)

    def test_login_sets_a_strict_http_only_cookie(self):
        self.assertEqual(self.login("wrong")[0], 401)
        status, headers, _ = self.login(self.token)
        self.assertEqual(status, 303)
        cookie = headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn(self.token, cookie)
        pair = cookie.split(";")[0]
        self.assertEqual(self.request("GET", "/api/leads", headers={"Cookie": pair})[0], 200)
        self.assertIn(b'id="msgs"', self.request("GET", "/", headers={"Cookie": pair})[2])

    def test_login_form(self):
        self.assertIn("Tokennya salah", self.login("wrong")[2].decode())
        self.assertEqual(self.request("GET", "/app.css")[0], 200)                    # the form needs it before the login
        self.assertNotIn("Secure", self.login(self.token)[1]["Set-Cookie"])
        body = urlencode({"token": self.token}).encode()
        headers = {"Origin": "null", "X-Forwarded-Proto": "https", "Content-Type": "application/x-www-form-urlencoded"}
        self.assertIn("Secure", self.request("POST", "/login", body, headers)[1]["Set-Cookie"])

    def test_feed_takes_its_key_instead_of_the_token(self):
        auth = {"Authorization": "Bearer " + self.token}
        feed = json.loads(self.request("GET", "/api/leads", headers=auth)[2])["feed"]
        self.assertNotIn(self.token, feed)
        self.assertEqual(self.request("GET", feed, host="leads.example.test:8750")[0], 200)
        for path in ("/api/leads/bookings.ics", "/api/leads/bookings.ics?key=wrong", "/api/leads/bookings.ics?key=" + self.token):
            self.assertEqual(self.request("GET", path)[0], 401, path)
        key = feed.split("=")[1]
        self.assertEqual(self.request("GET", "/api/leads?key=" + key)[0], 401)          # the key opens the feed only

    def test_login_from_another_site_is_refused(self):
        self.assertEqual(self.login(self.token, origin="http://attacker.example")[0], 403)


if __name__ == "__main__":
    unittest.main()
