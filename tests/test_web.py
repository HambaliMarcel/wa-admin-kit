"""The leads page over real HTTP, on a free loopback port."""
import http.client
import json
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

    def test_page_loads_nothing_from_outside(self):
        self.assertNotIn(b"fonts.googleapis", self.request("GET", "/")[2])

    def test_non_numeric_booking_id_is_a_400(self):
        body = json.dumps({"action": "delete", "id": "x"}).encode()
        self.assertEqual(self.request("POST", "/api/leads/booking", body, {"X-WA-Admin": "1"})[0], 400)

    def test_lead_status_update(self):
        api = self.p.web("leads_api")
        self.assertEqual(api.update_lead({"jid": PROSPECT, "status": "won"}), {"ok": True})
        json.dumps(api.overview())

    def test_open_host_needs_a_token(self):
        with self.assertRaises(ValueError):
            self.web.make_server("0.0.0.0", 0)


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

    def test_login_from_another_site_is_refused(self):
        self.assertEqual(self.login(self.token, origin="http://attacker.example")[0], 403)


if __name__ == "__main__":
    unittest.main()
