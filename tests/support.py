"""Shared set-up for the offline tests: no Hermes, no WhatsApp, no API calls.

Profile() builds a throwaway HERMES_HOME in a temp folder (admin profile + owner-guard + business.example.yaml) and
loads the plugins from there. Hermes' session variables and the Anthropic client are replaced by small fakes.
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
OWNER = "6281200000001"
PROSPECT = "6281299999999@s.whatsapp.net"

SESSION = {}                              # what Hermes' get_session_env returns
session_context = types.ModuleType("gateway.session_context")
session_context.get_session_env = lambda name, default="": SESSION.get(name, default)
session_context.set_session_vars = lambda **kw: None
session_context.clear_session_vars = lambda token: None
gateway = types.ModuleType("gateway")
gateway.session_context = session_context
sys.modules.update({"gateway": gateway, "gateway.session_context": session_context})


def _no_reply(**req):
    raise AssertionError("this test did not expect a model call")


class FakeAnthropic:
    """Stands in for anthropic.Anthropic: set FakeAnthropic.reply to a function of the request."""
    reply = staticmethod(_no_reply)
    calls, made = [], 0

    def __init__(self, **kw):
        FakeAnthropic.made += 1
        self.messages = self

    def with_options(self, **kw):
        return self

    def create(self, **req):
        FakeAnthropic.calls.append(req)
        return FakeAnthropic.reply(**req)


anthropic = types.ModuleType("anthropic")
anthropic.Anthropic = FakeAnthropic
anthropic.resources = types.SimpleNamespace(messages=types.SimpleNamespace(Messages=type("Messages", (), {"create": None})))
sys.modules["anthropic"] = anthropic


def response(text, inp=1000, out=100, stop="end_turn"):
    usage = types.SimpleNamespace(input_tokens=inp, output_tokens=out, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return types.SimpleNamespace(content=[types.SimpleNamespace(type="text", text=text)], usage=usage, stop_reason=stop)


def at(day, hour, minute=0, zone="Asia/Jakarta"):
    """A fake clock reading: March 2027, in the business's zone."""
    return datetime(2027, 3, day, hour, minute, tzinfo=ZoneInfo(zone)).timestamp()


def whatsapp_session(jid=PROSPECT, name="Budi"):
    SESSION.clear()
    SESSION.update({"HERMES_SESSION_PLATFORM": "whatsapp", "HERMES_SESSION_CHAT_TYPE": "dm", "HERMES_SESSION_CHAT_ID": jid,
                    "HERMES_SESSION_USER_ID": jid, "HERMES_SESSION_USER_NAME": name})


def source(jid=PROSPECT, name="Budi"):
    return types.SimpleNamespace(platform=types.SimpleNamespace(value="whatsapp"), user_id=jid, user_id_alt=None,
                                 chat_id=jid, chat_type="dm", user_name=name)


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    for old in [m for m in sys.modules if m == name or m.startswith(name + ".")]:
        del sys.modules[old]                    # the plugin is a package: its parts belong to one profile
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Profile:
    def __init__(self, persona="rental-example", business=None, **changes):
        """`business` replaces business.yaml's text; `changes` override single keys of the example."""
        self.tmp = Path(tempfile.mkdtemp(prefix="wa-admin-test-"))
        self.home = self.tmp / "profiles" / "admin"
        shutil.copytree(REPO / "hermes" / "admin-profile", self.home)
        shutil.copytree(REPO / "hermes" / "plugins", self.tmp / "plugins")
        src = REPO / "personas" / persona
        for f in ("SOUL.md", "VOICE.md", "STYLE.md"):
            shutil.copy(src / f if (src / f).exists() else REPO / "personas" / "rental-example" / f, self.home / f)
        if business is None:
            cfg = yaml.safe_load((REPO / "business.example.yaml").read_text(encoding="utf-8"))
            if (src / "business.yaml.part").exists():
                cfg.update(yaml.safe_load((src / "business.yaml.part").read_text(encoding="utf-8")))
            cfg.update(changes)
            business = yaml.safe_dump(cfg, allow_unicode=True)
        (self.home / "business.yaml").write_text(business, encoding="utf-8")
        self.sent = []
        SESSION.clear()
        FakeAnthropic.reply = staticmethod(_no_reply)
        FakeAnthropic.calls.clear()

    def plugin(self, name="wa_admin"):
        s = load(name, self.home / "plugins" / "wa-admin" / "__init__.py")
        s.base.send = lambda to, text, kind: self.sent.append((to, text, kind)) or 1      # nothing leaves the machine
        s.guard._report = lambda msg: None
        s.base._typing = lambda jid: None
        return s

    def guard(self):
        os.environ["WA_ADMIN_PROFILE"] = "admin"
        return load("owner_guard", self.tmp / "plugins" / "owner-guard" / "__init__.py")

    def web(self, name):
        """web/leads_api.py or web/server.py, bound to this profile."""
        os.environ["WA_ADMIN_HOME"] = str(self.home)
        api = load("leads_api", REPO / "web" / "leads_api.py")
        if name == "leads_api":
            return api
        sys.modules["leads_api"] = api
        return load("leads_server", REPO / "web" / "server.py")

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def add_lead(s, jid=PROSPECT, **cols):
    cols = {"jid": jid, "phone": jid.split("@")[0], "name": "Budi", "first_ts": 1.0, **cols}
    with s.base._db() as c:
        c.execute(f"INSERT INTO leads({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", tuple(cols.values()))


def one(s, sql, *args):
    with s.base._db() as c:
        return c.execute(sql, args).fetchone()
