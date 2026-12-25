"""Reading calendar feeds."""
import unittest

from support import Profile

ZONE_NAME = "Asia/Jakarta"


def calendar(*events):
    body = "".join(f"BEGIN:VEVENT\r\n{e.strip()}\r\nEND:VEVENT\r\n" for e in events)
    return ("BEGIN:VCALENDAR\r\nVERSION:2.0\r\n" + body + "END:VCALENDAR\r\n").replace("\r\n", "\n").replace("\n", "\r\n").encode()


class Parse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p = Profile()
        cls.addClassCleanup(p.close)
        s = p.plugin()
        cls.ical, cls.config = s.bookings.ical, s.base.bizconfig

    def stays(self, *events, zone=ZONE_NAME):
        stays, unread, skipped = self.ical.parse(calendar(*events), self.config.zone(zone), self.config.zone)
        return {uid: (a.isoformat(), b.isoformat()) for uid, (a, b) in stays.items()}, unread, skipped

    def one(self, text, **kw):
        return self.stays("UID:a\n" + text, **kw)[0].get("a")

    def test_all_day_end_is_the_check_out_day(self):
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270301\nDTEND;VALUE=DATE:20270304"), ("2027-03-01", "2027-03-04"))

    def test_all_day_without_an_end_takes_one_night(self):
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270301"), ("2027-03-01", "2027-03-02"))
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270301\nDTEND;VALUE=DATE:20270301"), ("2027-03-01", "2027-03-02"))

    def test_duration_instead_of_an_end(self):
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270301\nDURATION:P1W"), ("2027-03-01", "2027-03-08"))

    def test_times_are_read_on_the_business_clock(self):
        # 18:00 UTC on the 1st is already the 2nd in Jakarta
        self.assertEqual(self.one("DTSTART:20270301T180000Z\nDTEND:20270303T050000Z"), ("2027-03-02", "2027-03-03"))
        self.assertEqual(self.one("DTSTART;TZID=Asia/Jayapura:20270302T010000\nDTEND;TZID=Asia/Jayapura:20270304T120000"),
                         ("2027-03-01", "2027-03-04"))
        self.assertEqual(self.one("DTSTART:20270301T140000\nDTEND:20270302T120000"), ("2027-03-01", "2027-03-02"))

    def test_unknown_zone_name_is_read_on_the_business_clock(self):
        self.assertEqual(self.one('DTSTART;TZID="(GMT+07:00) Somewhere: a":20270301T140000\n'
                                  'DTEND;TZID="(GMT+07:00) Somewhere: a":20270302T120000'), ("2027-03-01", "2027-03-02"))

    def test_a_visit_within_one_day_takes_no_night(self):
        self.assertIsNone(self.one("DTSTART:20270301T100000\nDTEND:20270301T120000"))

    def test_folded_lines_are_joined(self):
        stays = self.stays("UID:abc\n def\nDTSTART;VALUE=DATE:2027\n\t0301\nDTEND;VALUE=DATE:20270302")[0]
        self.assertEqual(stays, {"abcdef": ("2027-03-01", "2027-03-02")})

    def test_cancelled_entries_are_left_out(self):
        self.assertEqual(self.stays("UID:a\nSTATUS:CANCELLED\nDTSTART;VALUE=DATE:20270301")[0], {})

    def test_broken_entries_do_not_spoil_the_rest(self):
        stays, unread, skipped = self.stays("UID:bad\nDTSTART:tomorrow", "UID:backwards\nDTSTART;VALUE=DATE:20270305\n"
                                            "DTEND;VALUE=DATE:20270301", "UID:nostart\nSUMMARY:x",
                                            "UID:good\nDTSTART;VALUE=DATE:20270301")
        self.assertEqual(list(stays), ["good"])
        self.assertEqual((unread, skipped), ({"bad", "backwards", "nostart"}, 3))

    def test_alarm_inside_an_entry_is_ignored(self):
        self.assertEqual(self.one("DTSTART;VALUE=DATE:20270301\nBEGIN:VALARM\nUID:other\nDTSTART;VALUE=DATE:20290101\nEND:VALARM"),
                         ("2027-03-01", "2027-03-02"))

    def test_a_repeating_entry_is_reported(self):
        stays, _, skipped = self.stays("UID:a\nDTSTART;VALUE=DATE:20270301\nRRULE:FREQ=WEEKLY")
        self.assertEqual((list(stays), skipped), (["a"], 1))

    def test_an_error_page_or_a_cut_file_is_not_a_calendar(self):
        whole = calendar("UID:a\nDTSTART;VALUE=DATE:20270301")
        for data in (b"<html>Sorry</html>", b"", whole[:-20]):
            with self.assertRaises(ValueError):
                self.ical.parse(data, self.config.zone(), self.config.zone)

    def test_the_feed_reads_back(self):
        data = self.ical.feed([("1@x", "2027-03-01", "2027-03-03")], 0).encode()
        stays = self.ical.parse(data, self.config.zone(), self.config.zone)[0]
        self.assertEqual([(u, str(a), str(b)) for u, (a, b) in stays.items()], [("1@x", "2027-03-01", "2027-03-03")])


if __name__ == "__main__":
    unittest.main()
