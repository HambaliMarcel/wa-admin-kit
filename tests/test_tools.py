"""The simulator, the peak calendar and the default paths."""
import os
import shutil
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from support import REPO, Profile, add_lead, load


class Simulator(unittest.TestCase):
    def test_prospect_prompt_names_the_business(self):
        p = Profile("seller-template", brand="Toko Contoh")
        self.addCleanup(p.close)
        shutil.copytree(REPO / "tools" / "sim", p.tmp / "sim")          # it writes its results next to itself
        env = {"HERMES_HOME": str(p.tmp), "WA_ADMIN_PROFILE": "admin", "SIM_SCENARIOS": "scenarios_seller",
               "ANTHROPIC_API_KEY": "test"}
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "argv", ["run_sim.py", "T1"]), \
                mock.patch.object(sys, "path", list(sys.path)), mock.patch.object(sys, "stdout", mock.Mock()):
            sim = load("run_sim", p.tmp / "sim" / "run_sim.py")
        self.assertIn("toko online Toko Contoh", sim.SIM_SYSTEM)
        self.assertNotIn("NAMA_TOKO", sim.SIM_SYSTEM)


class PeakCalendar(unittest.TestCase):
    def test_new_year_at_the_start_of_the_range_is_peak(self):
        p = Profile()
        self.addCleanup(p.close)
        h = p.plugin().bookings.holidays
        periods = h.peak_periods({}, date(2027, 1, 1), date(2027, 3, 1))
        self.assertIn("2027-01-02", [x for q in periods for x in (q["nights"] + [q["end"]])])


class Scripts(unittest.TestCase):
    def test_leads_script_runs_from_the_installed_folder(self):
        p = Profile(timezone="Asia/Makassar")
        self.addCleanup(p.close)
        add_lead(p.plugin(), last_in_ts=4e9)
        out = subprocess.run([sys.executable, "-B", str(p.home / "plugins" / "wa-admin" / "leads.py")], capture_output=True,
                             text=True, encoding="utf-8", timeout=30)
        self.assertIn("Budi", out.stdout, out.stderr)


class Paths(unittest.TestCase):
    def test_default_profile_folder_follows_hermes_home(self):
        with mock.patch.dict(os.environ, {"HERMES_HOME": str(Path("somewhere"))}):
            os.environ.pop("WA_ADMIN_HOME", None)
            api = load("leads_api_default", REPO / "web" / "leads_api.py")
        self.assertEqual(api.HOME, Path("somewhere") / "profiles" / "admin")


if __name__ == "__main__":
    unittest.main()
