"""Calendar sync: what lands in the bookings table, and which addresses are fetched. No network."""
import io
import os
import socket
import types
import unittest
from datetime import date, timedelta
from unittest import mock

from support import Profile, one

from test_ical import calendar

FEEDS = [{"name": "Airbnb", "url": "https://calendar.example.test/a.ics?s=secret"}]


def day(n):
    return date.today() + timedelta(n)


def stay(uid, start, end):
    return f"UID:{uid}\nDTSTART;VALUE=DATE:{day(start):%Y%m%d}\nDTEND;VALUE=DATE:{day(end):%Y%m%d}"


class Sync(unittest.TestCase):
    def setUp(self):
        self.p = Profile(calendars=FEEDS)
        self.addCleanup(self.p.close)
        self.s = self.p.plugin()
        self.b = self.s.bookings

    def sync(self, *events, data=None, error=None):
        def fetch(url):
            if error:
                raise error
            return calendar(*events) if data is None else data
        self.b.fetch = fetch
        self.b.sync_calendars()

    def rows(self):
        with self.s.base._db() as c:
            return c.execute("SELECT uid, start, end, source FROM bookings ORDER BY start").fetchall()

    def status(self):
        return one(self.s, "SELECT last_ok, error FROM calendars WHERE name='Airbnb'")

    def test_new_moved_and_cancelled_entries(self):
        self.sync(stay("a", 1, 3), stay("b", 5, 7))
        first = self.rows()
        self.assertEqual([r[0] for r in first], ["a", "b"])
        self.assertEqual(first[0][1:], (day(1).isoformat(), day(3).isoformat(), "Airbnb"))
        self.sync(stay("a", 2, 4), stay("c", 9, 10))
        self.assertEqual([(r[0], r[1]) for r in self.rows()], [("a", day(2).isoformat()), ("c", day(9).isoformat())])
        self.assertEqual(one(self.s, "SELECT what FROM trail ORDER BY rowid DESC")[0], "Airbnb: 1 baru, 1 pindah, 1 dibatalkan")

    def test_a_stay_that_is_over_stays_when_the_feed_drops_it(self):
        self.sync(stay("old", -5, -2), stay("now", -1, 2))
        self.sync()
        self.assertEqual([r[0] for r in self.rows()], ["old"])

    def test_old_history_is_not_imported(self):
        self.sync(stay("ancient", -400, -398))
        self.assertEqual(self.rows(), [])

    def test_a_calendar_that_cannot_be_read_keeps_its_bookings(self):
        self.sync(stay("a", 1, 3))
        read_at = self.status()[0]
        for kw in ({"error": TimeoutError("https://secret")}, {"data": b"<html>"},
                   {"error": self.b.CalendarError("server kalender menjawab 500")}):
            with self.assertLogs("wa-admin", "WARNING"):
                self.sync(**kw)
            self.assertEqual(len(self.rows()), 1)
            last_ok, error = self.status()
            self.assertEqual(last_ok, read_at)
            self.assertTrue(error)
            self.assertNotIn("secret", error)

    def test_a_broken_entry_keeps_what_was_known(self):
        self.sync(stay("a", 1, 3))
        self.sync("UID:a\nDTSTART:soon")
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("1 entri", self.status()[1])

    def test_an_owners_booking_is_never_touched(self):
        with self.s.base._db() as c:
            c.execute("INSERT INTO bookings(start, end, source) VALUES (?,?,'Airbnb')", (day(1).isoformat(), day(3).isoformat()))
        self.sync(stay("a", 1, 3))
        self.sync()
        self.assertEqual(self.rows(), [(None, day(1).isoformat(), day(3).isoformat(), "Airbnb")])

    def test_a_calendar_removed_from_the_config_takes_its_bookings(self):
        self.sync(stay("a", 1, 3))
        self.b.CALENDARS = []
        self.sync()
        self.assertEqual(self.rows(), [])
        self.assertIsNone(one(self.s, "SELECT 1 FROM calendars"))

    def test_the_admin_hears_merged_nights_without_names(self):
        self.sync(stay("a", 1, 3), stay("b", 3, 5), stay("c", 2, 4), stay("d", 8, 9))
        with self.s.base._db() as c:          # checks out today: tonight is free
            c.execute("INSERT INTO bookings(start, end, name) VALUES (?,?,'Rahasia')", (day(-2).isoformat(), day(0).isoformat()))
        fmt = lambda n: f"{day(n):%d-%m-%Y}"
        self.assertEqual(self.b.upcoming_bookings(), [f"check-in {fmt(1)} check-out {fmt(5)}",
                                                      f"check-in {fmt(8)} check-out {fmt(9)}"])


class Response:
    def __init__(self, status=200, body=b"", location=None):
        self.status, self.body, self.location, self.length = status, io.BytesIO(body), location, 0

    def getheader(self, name):
        return self.location

    def read1(self, n):
        return self.body.read(n)


class Fetch(unittest.TestCase):
    def setUp(self):
        self.p = Profile()
        self.addCleanup(self.p.close)
        self.b = self.p.plugin().bookings

    def fetch(self, url, *responses):
        asked, answers = [], list(responses)

        class Conn:
            def __init__(self, host, port, timeout):
                self.host = host

            def request(self, method, path, headers):
                asked.append((self.host, path))

            def getresponse(self):
                return answers.pop(0)

            def close(self):
                pass
        with mock.patch.object(self.b, "_PublicHTTPS", Conn):
            return self.b.fetch(url), asked

    def refused(self, url, *responses):
        with self.assertRaises(self.b.CalendarError) as e:
            self.fetch(url, *responses)
        return str(e.exception)

    def test_reads_and_follows_an_https_redirect(self):
        data, asked = self.fetch("https://a.example.test/x.ics?k=1", Response(302, location="https://b.example.test/y"),
                                 Response(200, b"data"))
        self.assertEqual(data, b"data")
        self.assertEqual(asked, [("a.example.test", "/x.ics?k=1"), ("b.example.test", "/y")])

    def test_only_https_also_after_a_redirect(self):
        for url in ("http://a.example.test/x.ics", "file:///etc/passwd", ""):
            self.assertIn("https", self.refused(url))
        self.assertIn("https", self.refused("https://a.example.test/", Response(301, location="http://a.example.test/")))

    def test_too_large_bad_status_and_endless_redirects_are_refused(self):
        self.assertIn("besar", self.refused("https://a.example.test/", Response(200, b"x" * (self.b.MAX_BYTES + 1))))
        self.assertIn("404", self.refused("https://a.example.test/", Response(404)))
        self.assertIn("redirect", self.refused("https://a.example.test/", *[Response(302, location="/again")] * 5))

    def test_private_addresses_are_never_connected_to(self):
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.2", "169.254.169.254", "100.64.0.1", "::1"):
            with mock.patch.object(socket, "getaddrinfo", return_value=[(0, 0, 0, "", (address, 443))]), \
                    mock.patch.object(socket, "create_connection") as connect:
                with self.assertRaisesRegex(self.b.CalendarError, "lokal"):
                    self.b.fetch("https://inside.example.test/x.ics")
                connect.assert_not_called()


class Connect(unittest.TestCase):
    def test_connects_to_a_checked_address_and_checks_the_certificate_name(self):
        p = Profile()
        self.addCleanup(p.close)
        b = p.plugin().bookings
        conn = b._PublicHTTPS("calendar.example.test", 443, timeout=5)
        conn._context = mock.Mock()
        found = [(0, 0, 0, "", ("2606:4700::1111", 443, 0, 0)), (0, 0, 0, "", ("1.1.1.1", 443))]
        with mock.patch.object(socket, "getaddrinfo", return_value=found), \
                mock.patch.object(socket, "create_connection", side_effect=[OSError("no IPv6"), "sock"]) as connect:
            conn.connect()
        self.assertEqual(connect.call_args.args[0], ("1.1.1.1", 443))
        conn._context.wrap_socket.assert_called_once_with("sock", server_hostname="calendar.example.test")


class GatewayStart(unittest.TestCase):
    """The calendars are read without waiting for somebody to write."""

    def test_the_loop_starts_in_the_gateway_only(self):
        p = Profile()
        self.addCleanup(p.close)
        s = p.plugin()
        started, timers = [], []
        s.followups._start_loop = lambda: started.append(1)
        timer = lambda seconds, fn: timers.append(fn) or mock.Mock()
        with mock.patch.object(s.followups.threading, "Timer", timer), mock.patch.dict(os.environ):
            os.environ.pop("_HERMES_GATEWAY", None)
            s.register(mock.Mock())                    # registered before the gateway has marked itself
            timers[0]()
            self.assertEqual(started, [])
            os.environ["_HERMES_GATEWAY"] = "1"
            timers[0]()
        self.assertEqual(started, [1])

    def test_owner_guard_starts_it_too(self):
        p = Profile()
        self.addCleanup(p.close)
        g = p.guard()
        admin = types.SimpleNamespace(start_with_gateway=mock.Mock())
        g._admin_plugin = lambda: admin
        g.register(mock.Mock())
        admin.start_with_gateway.assert_called_once()

    def test_the_loop_reads_calendars_before_anything_else(self):
        p = Profile()
        self.addCleanup(p.close)
        f = p.plugin().followups
        calls = []

        class Stop(Exception):
            pass

        def sleep(seconds):
            if seconds == 300:
                raise Stop
        f.sync_calendars = lambda: calls.append("sync")
        f.time = types.SimpleNamespace(sleep=sleep, time=lambda: 1000.0)
        with self.assertRaises(Stop):
            f._follow_loop()
        self.assertEqual(calls, ["sync"])


if __name__ == "__main__":
    unittest.main()
