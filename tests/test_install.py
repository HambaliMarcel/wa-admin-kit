"""tools/setup.py and tools/check.py, on throwaway Hermes folders."""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

from support import OWNER, REPO, load

sys.path.insert(0, str(REPO / "tools"))
import check                                                    # noqa: E402
import kit                                                      # noqa: E402

setup = load("kit_setup", REPO / "tools" / "setup.py")
PACKAGES = {"yaml": True, "tzdata": True, "zone": True}


def quiet(fn, *a, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = fn(*a, **kw)
    return code, out.getvalue()


def write_yaml(path, data):
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="hermes-test-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.admin = self.home / "profiles" / "admin"

    def run_setup(self, *extra):
        return quiet(setup.main, ["--hermes-home", str(self.home), *extra])

    def words(self):
        return {name.split()[0]: word for word, name in setup.install(self.home, "admin", dry_run=True)}


class Setup(Base):
    def test_into_an_empty_folder(self):
        code, out = self.run_setup()
        self.assertEqual(code, 0)
        for _, name in kit.kit_files("admin") + kit.owner_files("admin"):
            self.assertTrue((self.home / name).is_file(), name)
            self.assertIn(name, out)
        self.assertFalse((self.home / "config.yaml").exists())
        self.assertIn("reply_to_mode: 'off'", out)
        self.assertEqual(set(self.words().values()), {"unchanged", "kept"})

    def test_dry_run_writes_nothing(self):
        code, out = self.run_setup("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("added", out)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_owner_files_are_kept_and_changed_kit_files_backed_up(self):
        plugin = self.admin / "plugins" / "wa-admin"
        plugin.mkdir(parents=True)
        (plugin / "__init__.py").write_text("old plugin", encoding="utf-8")
        for name in ("business.yaml", "SOUL.md", "VOICE.md", "STYLE.md", ".env", "config.yaml"):
            (self.admin / name).write_text("mine: yes\n", encoding="utf-8")
        (self.home / "config.yaml").write_text("# my comment\nplugins:\n  enabled: [other]\n", encoding="utf-8")
        _, out = self.run_setup()
        for name in ("business.yaml", "SOUL.md", "VOICE.md", "STYLE.md", ".env", "config.yaml"):
            self.assertEqual((self.admin / name).read_text(encoding="utf-8"), "mine: yes\n", name)
        self.assertEqual((self.home / "config.yaml").read_text(encoding="utf-8"), "# my comment\nplugins:\n  enabled: [other]\n")
        backups = list(plugin.glob("__init__.py.bak-*"))
        self.assertEqual([b.read_text(encoding="utf-8") for b in backups], ["old plugin"])
        self.assertIn(backups[0].name, out)
        self.assertTrue(kit.same(plugin / "__init__.py", kit.PLUGIN / "__init__.py"))

    def test_only_missing_config_lines_are_printed(self):
        have = {"gateway": {"multiplex_profiles": True}, "display": {"platforms": {"whatsapp": {"streaming": False}}}}
        _, missing = kit.default_config(have, "admin", {"owners": [{"phone": OWNER}]})
        self.assertNotIn("display", missing)
        self.assertNotIn("multiplex_profiles", missing["gateway"])
        self.assertEqual([r["name"] for r in missing["gateway"]["profile_routes"]], ["owner-1", "admin-everyone-else"])

    def test_a_folder_that_is_not_there(self):
        self.assertEqual(quiet(setup.main, ["--hermes-home", str(self.home / "nope")])[0], 1)


class Check(Base):
    """A complete installation passes; then each thing is broken in turn."""

    def setUp(self):
        super().setUp()
        setup.install(self.home, "admin")
        self.biz = yaml.safe_load((REPO / "business.example.yaml").read_text(encoding="utf-8"))
        self.biz["brand"] = "Mine"
        write_yaml(self.admin / "business.yaml", self.biz)
        (self.admin / "SOUL.md").write_text("I sell things. Call {nama} by name.\n", encoding="utf-8")
        (self.admin / "plugins" / "wa-admin" / "peak.json").write_text("{}", encoding="utf-8")
        self.config = kit.default_config({}, "admin", self.biz)[1]
        write_yaml(self.home / "config.yaml", self.config)
        adapter = self.home / "hermes-agent" / "plugins" / "platforms" / "whatsapp" / "adapter.py"
        adapter.parent.mkdir(parents=True)
        adapter.write_text("self._reply_to_mode = config.reply_to_mode\n", encoding="utf-8")
        self.adapter, self.env, self.packages = adapter, {}, dict(PACKAGES)

    def problems(self):
        results = check.check(self.home, "admin", self.env, lambda home, zone: self.packages)
        return [f"{item}: {fix}" for item, fix in results if fix]

    def assert_problem(self, part):
        found = self.problems()
        self.assertTrue(any(part in p for p in found), found)
        self.assertNotIn("62812", " ".join(found))

    def edit_biz(self, **changes):
        write_yaml(self.admin / "business.yaml", {**self.biz, **changes})

    def test_a_complete_installation_passes(self):
        self.assertEqual(self.problems(), [])
        code, out = quiet(check.main, ["--hermes-home", str(self.home)], env={}, probe=lambda h, z: PACKAGES)
        self.assertEqual(code, 0, out)
        self.assertIn("All OK", out)
        self.assertNotIn("62812", out)

    def test_exit_code_on_a_problem(self):
        self.adapter.unlink()
        code, out = quiet(check.main, ["--hermes-home", str(self.home)], env={}, probe=lambda h, z: PACKAGES)
        self.assertEqual(code, 1)
        self.assertIn("FIX  bridge patch", out)

    def test_nothing_is_written(self):
        before = {p: p.stat().st_mtime_ns for p in self.home.rglob("*")}
        self.problems()
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.home.rglob("*")}, before)

    def test_kit_file_missing_or_changed(self):
        plugin = self.admin / "plugins" / "wa-admin"
        (plugin / "ical.py").unlink()
        (plugin / "guard.py").write_text("changed", encoding="utf-8")
        self.assert_problem("wa-admin/ical.py: missing")
        self.assert_problem("wa-admin/guard.py: differs from the kit")

    def test_owner_file_missing(self):
        (self.admin / ".env").unlink()
        self.assert_problem("profiles/admin/.env: missing")

    def test_business_yaml_values(self):
        for changes, part in (({"colour": "red"}, "colour: unknown key"), ({"human_delay": "yes"}, "human_delay: must be true"),
                              ({"bot_phone": "+62 812-0000"}, "bot_phone: use digits"), ({"timezone": "Mars/Base"}, "timezone: unknown"),
                              ({"owners": []}, "owners: list at least one"), ({"models": {"admin": "sonet"}}, "models.admin: not a Claude"),
                              ({"models": {"admin_effort": "huge"}}, "models.admin_effort"), ({"idr_per_usd": "many"}, "idr_per_usd"),
                              ({"page": "x"}, "page: must be a list of keys"), ({"prices": {"haiku": [1]}}, "prices"),
                              ({"deal": {"fields": {"a": "b"}}}, "deal.fields"), ({"calendars": {"a": 1}}, "calendars: must be a list"),
                              ({"calendars": [{"name": "A", "url": "http://x"}]}, "calendars[1].url: must start with https"),
                              ({"calendars": [{"url": "https://x"}]}, "calendars[1]: needs a name")):
            self.edit_biz(**changes)
            self.assert_problem(part)

    def test_business_yaml_that_does_not_parse_is_not_quoted(self):
        (self.admin / "business.yaml").write_text("owners:\n  - phone: '6281200000001\n", encoding="utf-8")
        self.assert_problem("not valid YAML")

    def test_still_the_example(self):
        shutil.copy(REPO / "business.example.yaml", self.admin / "business.yaml")
        shutil.copy(REPO / "personas" / "rental-example" / "SOUL.md", self.admin / "SOUL.md")
        self.assert_problem("business.yaml filled in")
        self.assert_problem("still the rental example")

    def test_placeholders(self):
        (self.admin / "SOUL.md").write_text("Toko {NAMA_TOKO}\n", encoding="utf-8")
        (self.admin / "VOICE.md").write_text("ok\nTODO: tone\n", encoding="utf-8")
        self.assert_problem("SOUL.md has no placeholders: fill in line 1")
        self.assert_problem("VOICE.md has no placeholders: fill in line 2")

    def test_peak_calendar_never_built(self):
        (self.admin / "plugins" / "wa-admin" / "peak.json").unlink()
        self.assert_problem("holidays.py")

    def test_plugins_and_their_order(self):
        for enabled, part in ((["other"], "add it to plugins.enabled"), (["owner-guard", "other"], "move it to the end")):
            write_yaml(self.home / "config.yaml", {**self.config, "plugins": {"enabled": enabled}})
            self.assert_problem("plugin owner-guard enabled and last: " + part)
        write_yaml(self.admin / "config.yaml", {"plugins": {"enabled": []}})
        self.assert_problem("plugin wa-admin enabled")
        self.assert_problem("admin profile has no WhatsApp tools")
        self.assert_problem("admin profile has no memory")

    def test_routes(self):
        routes = self.config["gateway"]["profile_routes"]
        for changed, part in ((routes[1:], "route for owner 1"), (routes[:2] + routes[3:], "route for the bot's own number"),
                              (routes[:-1], "catch-all route"), (routes[-1:] + routes[:-1], "above the catch-all")):
            write_yaml(self.home / "config.yaml", {**self.config, "gateway": {"multiplex_profiles": True, "profile_routes": changed}})
            self.assert_problem(part)

    def test_whatsapp_settings_and_missing_config(self):
        write_yaml(self.home / "config.yaml", {**self.config, "platforms": {"whatsapp": {"enabled": True, "reply_to_mode": False}},
                                               "display": {}, "gateway": {"profile_routes": self.config["gateway"]["profile_routes"]}})
        for part in ("reply_to_mode", "restart notices", "streaming", "several profiles"):
            self.assert_problem(part)
        (self.home / "config.yaml").unlink()
        self.assert_problem("config.yaml: missing")

    def test_bridge_patch_not_applied(self):
        self.adapter.write_text("payload['replyTo'] = reply_to\n", encoding="utf-8")
        self.assert_problem("apply hermes/patches")

    def test_hermes_python(self):
        self.packages = None
        self.assert_problem("Hermes' Python")
        self.packages = {"yaml": False, "tzdata": True, "zone": True}
        self.assert_problem("yaml in Hermes' Python")
        self.packages = {"yaml": True, "tzdata": False, "zone": False}
        self.assertEqual(self.problems(), [])                    # Jakarta needs no time zone data
        self.edit_biz(timezone="Asia/Singapore")
        self.assert_problem("tzdata in Hermes' Python")

    def test_probe_without_a_hermes_python(self):
        self.assertIsNone(check.probe(self.home, "Asia/Jakarta"))

    def test_token_needed_when_the_page_is_used_from_elsewhere(self):
        self.edit_biz(page_url="http://pc.example.test:8750/")
        self.assert_problem("set WA_ADMIN_TOKEN")
        self.env = {"WA_ADMIN_TOKEN": "test-token-not-a-secret"}
        self.assertEqual(self.problems(), [])


if __name__ == "__main__":
    unittest.main()
