import unittest

from support import PROSPECT, SESSION, Profile, source


class Config(unittest.TestCase):
    def setUp(self):
        self.p = Profile()
        self.addCleanup(self.p.close)

    def test_business_yaml_is_loaded(self):
        s = self.p.plugin()
        self.assertEqual((s.ADMIN_NAME, s.OFFER, s.BROKEN), ("Cindy", "Arunika 1BR", ""))
        self.assertEqual(s.OWNERS, ("6281200000001", "6281200000002"))

    def test_funnel_prompt_and_schema(self):
        s = self.p.plugin()
        self.assertEqual(s.DEAL_TITLE, "BOOKING SIAP")
        self.assertIn("bk_price", s.FUNNEL_SCHEMA["required"])
        for part in ("Arunika Park 1BR", "owner_questions", "booking_ready"):
            self.assertIn(part, s.FUNNEL_SYSTEM)


class BrokenConfig(unittest.TestCase):
    def assert_not_serving(self, **profile):
        p = Profile(**profile)
        self.addCleanup(p.close)
        with self.assertLogs("wa-admin", "ERROR"):
            s = p.plugin()
        with self.assertLogs("wa-admin", "ERROR"):
            d = s.dispatch_check(source(), "halo", [PROSPECT])
        self.assertEqual(d["action"], "skip")

    def test_unreadable_yaml_drops_every_message(self):
        self.assert_not_serving(business="owners: [unclosed")

    def test_no_owners_drops_every_message(self):
        self.assert_not_serving(owners=[])

    def test_unknown_timezone_drops_every_message(self):
        self.assert_not_serving(timezone="Nowhere/City")


class HermesImport(unittest.TestCase):
    def test_missing_session_module_is_logged_once(self):
        import sys
        p = Profile()
        self.addCleanup(p.close)
        s = p.plugin()
        real = sys.modules["gateway.session_context"]
        sys.modules["gateway.session_context"] = None               # import raises
        self.addCleanup(sys.modules.__setitem__, "gateway.session_context", real)
        SESSION.clear()
        with self.assertLogs("wa-admin", "ERROR") as logs:
            s._env("HERMES_SESSION_PLATFORM")
            s._env("HERMES_SESSION_CHAT_ID")
        self.assertEqual(len(logs.output), 1)


if __name__ == "__main__":
    unittest.main()
