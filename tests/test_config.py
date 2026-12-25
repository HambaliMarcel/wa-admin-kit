import unittest
from datetime import datetime, timedelta
from unittest import mock

import yaml

from support import PROSPECT, REPO, SESSION, Profile, source


class Config(unittest.TestCase):
    def setUp(self):
        self.p = Profile()
        self.addCleanup(self.p.close)

    def test_business_yaml_is_loaded(self):
        s = self.p.plugin()
        self.assertEqual((s.base.ADMIN_NAME, s.base.OFFER, s.base.BROKEN), ("Cindy", "Arunika 1BR", ""))
        self.assertEqual(s.base.OWNERS, ("6281200000001", "6281200000002"))

    def test_funnel_prompt_and_schema(self):
        s = self.p.plugin()
        self.assertEqual(s.base.DEAL_TITLE, "BOOKING SIAP")
        self.assertIn("bk_price", s.funnel.FUNNEL_SCHEMA["required"])
        for part in ("Arunika Park 1BR", "owner_questions", "booking_ready"):
            self.assertIn(part, s.funnel.FUNNEL_SYSTEM)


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


class Zones(unittest.TestCase):
    def test_indonesian_zones_work_without_time_zone_data(self):
        p = Profile(timezone="Asia/Makassar")
        self.addCleanup(p.close)
        s = p.plugin()
        config = s.base.bizconfig

        def missing(name):
            raise KeyError(name)
        with mock.patch.object(config, "ZoneInfo", missing):
            for name, hours in (("Asia/Jakarta", 7), ("Asia/Pontianak", 7), ("Asia/Makassar", 8), ("Asia/Jayapura", 9)):
                self.assertEqual(datetime(2027, 1, 1, tzinfo=config.zone(name)).utcoffset(), timedelta(hours=hours))
            self.assertEqual(config.validate({"owners": [{"phone": "6281200000001"}], "timezone": "Asia/Jayapura"})[1], [])
            with self.assertRaises(KeyError):
                config.zone("Europe/London")


class Schema(unittest.TestCase):
    def test_the_example_and_the_templates_have_no_problems(self):
        p = Profile()
        self.addCleanup(p.close)
        config = p.plugin().base.bizconfig
        for persona in ("rental-example", "seller-template", "cs-template"):
            data = yaml.safe_load((REPO / "business.example.yaml").read_text(encoding="utf-8"))
            part = REPO / "personas" / persona / "business.yaml.part"
            if part.exists():
                data.update(yaml.safe_load(part.read_text(encoding="utf-8")))
            self.assertEqual(config.validate(data)[1:], ([], []), persona)

    def test_a_wrong_value_is_named_at_start(self):
        p = Profile(follow_up=["a"])
        self.addCleanup(p.close)
        with self.assertLogs("wa-admin", "ERROR") as logs:
            s = p.plugin()
        self.assertIn("follow_up: must be a list of keys and values", logs.output[0])
        self.assertTrue(s.base.BROKEN)

    def test_an_unknown_key_only_warns(self):
        p = Profile(colour="red")
        self.addCleanup(p.close)
        with self.assertLogs("wa-admin", "WARNING") as logs:
            s = p.plugin()
        self.assertIn("colour: unknown key", logs.output[0])
        self.assertEqual(s.base.BROKEN, "")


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
            s.base._env("HERMES_SESSION_PLATFORM")
            s.base._env("HERMES_SESSION_CHAT_ID")
        self.assertEqual(len(logs.output), 1)


if __name__ == "__main__":
    unittest.main()
