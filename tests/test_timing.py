"""Follow-ups and the morning jobs, with a fake clock."""
import threading
import unittest

from support import PROSPECT, Profile, add_lead, at, one


class Base(unittest.TestCase):
    zone = "Asia/Jakarta"

    def setUp(self):
        self.p = Profile(timezone=self.zone)
        self.addCleanup(self.p.close)
        self.s = self.p.plugin()
        self.s.followups._compose = lambda jid, task: ["halo lagi kak"]

    def trail(self):
        with self.s.base._db() as c:
            return [x for (x,) in c.execute("SELECT what FROM trail ORDER BY rowid")]


class FollowUp(Base):
    def quiet_since(self, ts, **cols):
        add_lead(self.s, last_in_ts=ts - 60, last_out_ts=ts, **cols)

    def test_only_between_8_and_21(self):
        self.quiet_since(at(8, 12))
        self.assertEqual(self.s.followups.follow_up_due(at(10, 7, 59)), [])
        self.assertEqual(self.s.followups.follow_up_due(at(10, 21, 0)), [])
        self.assertEqual(self.s.followups.follow_up_due(at(10, 8, 0)), [PROSPECT])
        self.assertEqual(self.s.followups.follow_up_due(at(10, 8, 5)), [])

    def test_waits_24_hours(self):
        self.quiet_since(at(9, 12))
        self.assertEqual(self.s.followups.follow_up_due(at(10, 11, 59)), [])
        self.assertEqual(self.s.followups.follow_up_due(at(10, 12, 0)), [PROSPECT])

    def test_second_nudge_for_warm_leads(self):
        self.quiet_since(at(8, 12), stage="warm")
        self.s.followups.follow_up_due(at(10, 10))
        self.assertEqual(self.s.followups.follow_up_due(at(12, 9, 59)), [])
        self.assertEqual(self.s.followups.follow_up_due(at(12, 10, 0)), [PROSPECT])

    def test_failed_send_leaves_a_trail_entry(self):
        self.quiet_since(at(8, 12))
        self.s.base.send = lambda to, text, kind: 0
        self.assertEqual(self.s.followups.follow_up_due(at(10, 10)), [])
        self.assertIn("GAGAL", self.trail()[-1])

    def test_empty_model_answer_sends_nothing(self):
        self.quiet_since(at(8, 12))
        self.s.followups._compose = lambda jid, task: []
        self.assertEqual(self.s.followups.follow_up_due(at(10, 10)), [])
        self.assertEqual(self.p.sent, [])

    def test_fixed_text_only_when_composing_failed(self):
        self.quiet_since(at(8, 12))
        self.s.followups._compose = lambda jid, task: None
        self.s.followups.follow_up_due(at(10, 10))
        self.assertEqual(self.p.sent[0][1], self.s.followups.FOLLOW_TEXT)


class BusinessZone(FollowUp):
    """The same clock rules hold on the business's clock, not the PC's."""
    zone = "America/New_York"

    def test_hours_follow_the_configured_zone(self):
        self.quiet_since(at(8, 12, zone=self.zone))
        self.assertEqual(self.s.followups.follow_up_due(at(10, 10)), [])                       # 10:00 in Jakarta, night there
        self.assertEqual(self.s.followups.follow_up_due(at(10, 10, zone=self.zone)), [PROSPECT])

    # the inherited cases read Jakarta time, so they do not apply here
    test_only_between_8_and_21 = test_waits_24_hours = test_second_nudge_for_warm_leads = None
    test_failed_send_leaves_a_trail_entry = test_empty_model_answer_sends_nothing = None
    test_fixed_text_only_when_composing_failed = None


class Morning(Base):
    def setUp(self):
        super().setUp()
        add_lead(self.s, awaiting_ts=at(9, 23), asked='["ada parkir?"]')

    def digests(self):
        return [x for x in self.p.sent if x[2] == "owner-digest"]

    def test_digest_at_0730_and_update_at_0830(self):
        self.s.followups.morning_due(at(10, 7, 29))
        self.assertEqual(self.p.sent, [])
        self.assertEqual(self.s.followups.morning_due(at(10, 7, 30)), [])
        self.assertEqual(len(self.digests()), len(self.s.base.OWNERS))
        self.assertEqual(self.s.followups.morning_due(at(10, 8, 29)), [])
        self.assertEqual(self.s.followups.morning_due(at(10, 8, 30)), [PROSPECT])
        self.assertEqual(self.s.followups.morning_due(at(10, 8, 35)), [])
        self.assertEqual(len(self.digests()), len(self.s.base.OWNERS))

    def test_nothing_after_11(self):
        self.assertEqual(self.s.followups.morning_due(at(10, 11, 0)), [])
        self.assertEqual(self.p.sent, [])

    def test_digest_is_claimed_in_one_statement(self):
        real = self.s.followups._setting                   # a second caller that read "not sent yet" just before the first one wrote
        self.s.followups._setting = lambda c, k, default="": default if k == "digest_date" else real(c, k, default)
        self.s.followups.morning_due(at(10, 7, 30))
        self.s.followups.morning_due(at(10, 7, 30))
        self.assertEqual(len(self.digests()), len(self.s.base.OWNERS))


class OneLoop(unittest.TestCase):
    def test_two_copies_of_the_plugin_start_one_loop(self):
        p = Profile()
        self.addCleanup(p.close)
        a, b = p.plugin("wa_admin_a"), p.plugin("wa_admin_b")
        started, stop = [], threading.Event()
        self.addCleanup(stop.set)
        a.followups._follow_loop = b.followups._follow_loop = lambda: (started.append(1), stop.wait())
        a.followups._start_loop()
        b.followups._start_loop()
        a.followups._start_loop()
        stop.set()
        for t in threading.enumerate():
            if t.name == "wa-admin-followup":
                t.join(5)
        self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
