"""The leads page's numbers, export, search, bookings and calendar feed."""
import csv
import io
import json
import time
import unittest
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from support import OWNER, Profile, add_lead

ZONE = ZoneInfo("Asia/Jakarta")


def jid(n):
    return f"62812999000{n:02d}@s.whatsapp.net"


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Profile(idr_per_usd=10000)
        self.addCleanup(self.p.close)
        self.s = self.p.plugin()
        self.api = self.p.web("leads_api")

    def msg(self, who, ts, role, text="halo"):
        with self.s.base._db() as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (who, ts, role, text))

    def book(self, start, end, **kw):
        return self.api.booking({"action": "add", "start": start, "end": end, **kw})


class Stats(Base):
    def test_small_known_set(self):
        now = time.time()
        for n, cols in enumerate([{"stage": "cold", "cost_usd": 0.1}, {"stage": "warm", "cost_usd": 0.2},
                                  {"stage": "hot", "booking_ts": now, "cost_usd": 0.3},
                                  {"stage": "cold", "status": "won", "cost_usd": 0.4}], 1):
            add_lead(self.s, jid(n), first_ts=now, **cols)
            self.msg(jid(n), now, "prospect")
            self.msg(jid(n), now + n * 10, "admin")
            self.msg(jid(n), now + 500, "admin")
        add_lead(self.s, jid(5), first_ts=now, hidden=1, stage="hot", cost_usd=9)
        add_lead(self.s, jid(6), first_ts=now, note="SIMULASI R1", stage="hot", cost_usd=9)
        add_lead(self.s, f"{OWNER}@s.whatsapp.net", first_ts=now, stage="hot", cost_usd=9)
        add_lead(self.s, jid(7) + "~tes-1", phone="6281", first_ts=now, cost_usd=9)
        add_lead(self.s, jid(8), first_ts=now - 40 * 86400, stage="hot", cost_usd=9)
        r = self.api.stats(7)
        json.dumps(r)
        self.assertEqual(r["funnel"], {"new": 4, "warm": 3, "hot": 2, "deal": 2, "won": 1})
        self.assertEqual(r["conversion"], {"new_to_warm": 0.75, "warm_to_hot": 0.667, "hot_to_deal": 1.0, "deal_to_won": 0.5})
        self.assertEqual(r["first_reply_median_s"], 25)
        self.assertEqual(r["cost_idr"], {"total": 10000, "per_lead": 2500, "per_won": 10000})
        self.assertEqual(len(r["new_per_day"]), 7)
        self.assertEqual(r["new_per_day"][-1], {"date": r["to"], "leads": 4})

    def test_empty(self):
        r = self.api.stats(30)
        self.assertEqual(r["conversion"]["new_to_warm"], None)
        self.assertEqual((r["first_reply_median_s"], r["cost_idr"]["per_lead"], r["cost_idr"]["per_won"]), (None, None, None))

    def test_nights_are_counted_once_per_month(self):
        first = datetime.now(ZONE).date().replace(day=1)
        following = (first + timedelta(32)).replace(day=1)
        with self.s.base._db() as c:
            for start, end in ((first, first + timedelta(3)), (first + timedelta(1), first + timedelta(4)),
                               (following - timedelta(1), following + timedelta(2))):
                c.execute("INSERT INTO bookings(start, end) VALUES (?,?)", (start.isoformat(), end.isoformat()))
        months = self.api.stats(30)["nights_booked"]
        self.assertEqual([m["nights"] for m in months], [5, 2, 0])
        self.assertEqual(months[0], {"month": f"{first:%Y-%m}", "nights": 5, "days": (following - first).days})


class Export(Base):
    def rows(self, **kw):
        data = self.api.export_csv(**kw)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))

    def test_columns_and_values(self):
        ts = datetime(2027, 3, 1, 9, 30, tzinfo=ZONE).timestamp()
        add_lead(self.s, jid(1), name="Sari", stage="warm", summary="mau 2 malam", cost_usd=0.5, last_in_ts=ts,
                 info=json.dumps({"needs": "sewa harian", "bk_price": "760rb"}))
        self.msg(jid(1), ts, "prospect")
        self.msg(jid(1), ts + 3600, "admin")
        row = self.rows()[0]
        self.assertEqual((row["Nama"], row["Telepon"], row["Tahap"], row["Status"]), ("Sari", "62 81299900001", "warm", "active"))
        self.assertEqual((row["Chat pertama"], row["Pesan terakhir"]), ("2027-03-01 09:30", "2027-03-01 10:30"))
        self.assertEqual((row["Kebutuhan"], row["Deal: Harga"], row["Biaya AI (Rp)"]), ("sewa harian", "760rb", "5000"))

    def test_formulas_are_made_harmless(self):
        for n, name in enumerate(('=HYPERLINK("x")', "+1", "-1", "@SUM(A1)", "\tx"), 1):
            add_lead(self.s, jid(n), name=name, last_in_ts=time.time())
        self.assertTrue(all(r["Nama"].startswith("'") for r in self.rows()))

    def test_filters(self):
        now = time.time()
        add_lead(self.s, jid(1), name="a", last_in_ts=now, stage="hot")
        add_lead(self.s, jid(2), name="b", last_in_ts=now - 10 * 86400, status="won")
        add_lead(self.s, jid(3), name="c", last_in_ts=now, hidden=1)
        add_lead(self.s, jid(4), name="d", last_in_ts=now, status="blocked", blocked_until=now - 1)
        names = lambda **kw: sorted(r["Nama"] for r in self.rows(**kw))
        self.assertEqual(names(), ["a", "b", "d"])
        self.assertEqual(names(days=7), ["a", "d"])
        self.assertEqual(names(stage="hot"), ["a"])
        self.assertEqual(names(status="active"), ["a", "d"])
        self.assertIsNone(self.api.export_csv(stage="boiling"))


class Search(Base):
    def setUp(self):
        super().setUp()
        add_lead(self.s, jid(1), name="Sari Dewi", last_in_ts=100)
        add_lead(self.s, jid(2), name="Budi", last_in_ts=200)
        add_lead(self.s, jid(3), name="Hidden", hidden=1)
        self.msg(jid(1), 100, "prospect", "x" * 100 + " ada parkir motor? " + "y" * 200)
        self.msg(jid(2), 150, "prospect", "Parkir mobil ada?")
        self.msg(jid(2), 200, "admin", "ada kak")
        self.msg(jid(3), 300, "prospect", "parkir")

    def found(self, q):
        return [r["jid"] for r in self.api.search(q)["results"]]

    def test_messages_newest_first_with_a_short_piece(self):
        results = self.api.search("parkir")["results"]
        self.assertEqual([r["jid"] for r in results], [jid(2), jid(1)])
        self.assertEqual((results[0]["snippet"], results[0]["role"], results[0]["ts"]), ("Parkir mobil ada?", "prospect", 150))
        self.assertIn("parkir motor", results[1]["snippet"])
        self.assertLess(len(results[1]["snippet"]), 130)

    def test_names_and_numbers(self):
        self.assertEqual(self.found("sari"), [jid(1)])
        self.assertEqual(self.found("0812-9990-0002"), [jid(2)])
        self.assertEqual(self.api.search("budi")["results"][0]["snippet"], "ada kak")

    def test_wildcards_are_plain_text(self):
        self.assertEqual(self.found("%"), [])
        self.assertEqual(self.found("_"), [])
        self.assertEqual(self.found("  "), [])

    def test_at_most_50(self):
        with self.s.base._db() as c:
            c.executemany("INSERT INTO leads(jid, name) VALUES (?, 'Banyak')", [(jid(n),) for n in range(10, 70)])
        self.assertEqual(len(self.found("banyak")), 50)


class Bookings(Base):
    def test_an_overlap_is_refused_and_named(self):
        self.assertEqual(self.book("2027-03-01", "2027-03-04", source="Mamikos"), {"ok": True})
        for start, end in (("2027-03-03", "2027-03-06"), ("2027-02-27", "2027-03-02"), ("2027-03-02", "2027-03-03"),
                           ("2027-02-01", "2027-04-01")):
            r = self.book(start, end)
            self.assertFalse(r["ok"], (start, end))
            self.assertIn("01/03/2027 s/d 04/03/2027 (Mamikos)", r["error"])
            self.assertEqual(r["clash"], [{"id": 1, "start": "2027-03-01", "end": "2027-03-04", "source": "Mamikos",
                                           "name": "", "synced": False}])
        self.assertEqual(len(self.api.overview()["bookings"]), 1)

    def test_check_out_day_is_free(self):
        self.book("2027-03-01", "2027-03-04")
        self.assertEqual(self.book("2027-03-04", "2027-03-05"), {"ok": True})
        self.assertEqual(self.book("2027-02-27", "2027-03-01"), {"ok": True})

    def test_a_stay_needs_a_night(self):
        self.assertIsNone(self.book("2027-03-01", "2027-03-01"))

    def test_a_calendar_booking_cannot_be_deleted_by_hand(self):
        with self.s.base._db() as c:
            c.execute("INSERT INTO bookings(start, end, source, uid) VALUES ('2099-01-01', '2099-01-02', 'Airbnb', 'u')")
        self.assertTrue(self.api.overview()["bookings"][0]["synced"])
        r = self.api.booking({"action": "delete", "id": 1})
        self.assertIn("Airbnb", r["error"])
        self.assertEqual(len(self.api.overview()["bookings"]), 1)

    def test_a_moved_calendar_entry_changes_the_revision(self):
        self.book("2027-03-01", "2027-03-04")
        before = self.api.revision()
        with self.s.base._db() as c:
            c.execute("UPDATE bookings SET start='2027-03-02'")
        self.assertNotEqual(self.api.revision(), before)

    def test_feed_has_own_bookings_without_names(self):
        start, end = date.today() + timedelta(5), date.today() + timedelta(7)
        self.book(start.isoformat(), end.isoformat(), name="Sari", note="bayar lunas", jid=jid(1))
        with self.s.base._db() as c:
            c.execute("INSERT INTO bookings(start, end, source, uid) VALUES ('2099-01-01', '2099-01-02', 'Airbnb', 'u')")
        feed = self.api.bookings_feed().decode()
        self.assertEqual(feed.count("BEGIN:VEVENT"), 1)
        self.assertIn(f"DTSTART;VALUE=DATE:{start:%Y%m%d}\r\nDTEND;VALUE=DATE:{end:%Y%m%d}", feed)
        for secret in ("Sari", "lunas", "62812"):
            self.assertNotIn(secret, feed)


class Calendars(unittest.TestCase):
    def test_overview_shows_when_each_calendar_was_read_without_its_address(self):
        p = Profile(calendars=[{"name": "Airbnb", "url": "https://calendar.example.test/x?s=secret"}])
        self.addCleanup(p.close)
        s = p.plugin()

        def fetch(url):
            raise s.bookings.CalendarError("server kalender menjawab 500")
        s.bookings.fetch = fetch
        api = p.web("leads_api")
        self.assertEqual(api.overview()["calendars"], [{"name": "Airbnb", "bookings": 0, "last_try": None, "last_ok": None,
                                                        "error": ""}])
        with self.assertLogs("wa-admin", "WARNING"):
            s.bookings.sync_calendars()
        o = api.overview()
        self.assertEqual(o["calendars"][0]["error"], "server kalender menjawab 500")
        self.assertIsNotNone(o["calendars"][0]["last_try"])
        self.assertNotIn("secret", json.dumps(o))


if __name__ == "__main__":
    unittest.main()
