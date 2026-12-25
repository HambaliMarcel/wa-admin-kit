"""What every part of the plugin uses: the business config, the database, Hermes' session and the WhatsApp bridge."""
import json
import logging
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from . import bizconfig, storage
from .storage import is_test, setting as _setting, trail as _trail

HOME = Path(__file__).resolve().parents[2]                      # the admin profile (SOUL.md, VOICE.md, business.yaml)
DB = HOME / "leads.db"
log = logging.getLogger("wa-admin")

# Raising here would leave Hermes running this profile without any of the hooks, so a config that can't be used is
# reported in BROKEN and every prospect message is dropped instead.
CFG, _errors, _warnings = bizconfig.load(HOME / "business.yaml")
ZONE = bizconfig.zone(CFG.get("timezone"))
BROKEN = "; ".join(_errors)
if BROKEN:
    log.error("wa-admin: NOT SERVING, business.yaml is unusable: %s", BROKEN)
for _w in _warnings:
    log.warning("wa-admin: business.yaml: %s", _w)

ADMIN_NAME = CFG.get("admin_name", "Admin")
BRAND = CFG.get("brand", "")
OFFER = CFG.get("offer", BRAND)
CUSTOMER = CFG.get("customer_word", "calon")
CC = str(CFG.get("country_code", "62"))
OWNER_NAMES = {str(o["phone"]): o.get("name", "") for o in CFG.get("owners") or []}
OWNERS = tuple(OWNER_NAMES)
WA = ("whatsapp", "whatsapp_cloud")
BRIDGE = CFG.get("bridge_url", "http://127.0.0.1:3000/send")
PAGE = CFG.get("page_url", "")
TZ = CFG.get("timezone_label", "WIB")
DEAL = CFG.get("deal") or {}
DEAL_TITLE = DEAL.get("title", "DEAL SIAP")
DEAL_FIELDS = DEAL.get("fields") or bizconfig.DEAL_FIELDS
PEAK = CFG.get("peak_calendar") or {}
IDR_PER_USD = CFG.get("idr_per_usd") or bizconfig.IDR_PER_USD
STAGES = {"cold": 0, "warm": 1, "hot": 2}

_lock = threading.Lock()
_timers = {}                 # jid -> pending classify timer
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def _db():
    return storage.connect(DB)


def _local(ts=None):
    """`ts` (default now) on the business's clock, whatever the PC's own time zone is."""
    return datetime.fromtimestamp(time.time() if ts is None else ts, ZONE)


def chat_link(jid):
    """The leads page, opened at this chat. "" when business.yaml has no page_url."""
    return f"{PAGE}#lead={quote(jid, safe='')}" if PAGE else ""


def _clean_name(name):
    """A display name is the sender's own text and ends up in prompts and owner notices: one short printable line."""
    return "".join(ch for ch in " ".join(str(name or "").split()) if ch.isprintable())[:60]


_env_failed = False


def _env(name):
    global _env_failed
    try:
        from gateway.session_context import get_session_env
        return get_session_env(name) or ""
    except Exception as e:
        if not _env_failed:
            _env_failed = True
            log.error("wa-admin: Hermes session info unavailable, chats are NOT logged or polished: %r", e)
        return ""


def _phone_of(*ids):
    """Best guess at a real phone number (62...) among the sender's identifiers and their LID aliases."""
    try:
        from gateway.whatsapp_identity import expand_whatsapp_aliases
        al = set().union(*(expand_whatsapp_aliases(i) for i in ids if i))
    except Exception:
        al = {i.split("@")[0].split(":")[0] for i in ids if i}
    phones = sorted(a for a in al if a.isdigit() and a.startswith(CC) and 9 <= len(a) <= 14)
    return phones[0] if phones else ""


def _whatsapp_dm():
    return _env("HERMES_SESSION_PLATFORM").lower() in WA and _env("HERMES_SESSION_CHAT_TYPE") != "group"


# --- WhatsApp out ----------------------------------------------------------------------------------------
def send(to, text, kind):
    """Send through the local bridge; `to` is a phone number or a JID. Logged in the sent table either way."""
    jid = to if "@" in to else f"{to}@s.whatsapp.net"
    ok, err = 0, None
    try:
        req = urllib.request.Request(BRIDGE, json.dumps({"chatId": jid, "message": text}).encode(),
                                     {"Content-Type": "application/json"})
        r = json.loads(urllib.request.urlopen(req, timeout=30).read() or b"{}")
        ok = 1 if r.get("success", True) and not r.get("error") else 0
        err = r.get("error")
    except Exception as e:
        err = repr(e)[:200]
    with _lock, _db() as c:
        c.execute("INSERT INTO sent VALUES (?,?,?,?,?)", (time.time(), jid, kind, ok, err))
    if not ok:
        log.warning("wa-admin: %s to %s failed: %s", kind, jid, err)
    return ok


def _typing(jid):
    try:
        req = urllib.request.Request(BRIDGE.rsplit("/", 1)[0] + "/typing", json.dumps({"chatId": jid}).encode(),
                                     {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:
        pass


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        log.warning("wa-admin: %s failed: %r", fn.__name__, e)
