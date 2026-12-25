"""The leads page's data: reads and edits the wa-admin plugin's leads.db, and sends the owner's own messages through
the same local WhatsApp bridge. Whatever is set here (stage, take-over, per-lead and general instructions, admin
on/off) the plugin reads on the prospect's next message.

WA_ADMIN_HOME points at the admin profile folder (the one with business.yaml and leads.db).
"""
import json
import os
import sqlite3
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERMES = Path(os.environ.get("HERMES_HOME") or Path.home() / ("AppData/Local/hermes" if os.name == "nt" else ".hermes"))
HOME = Path(os.environ.get("WA_ADMIN_HOME") or HERMES / "profiles" / "admin")
DB = HOME / "leads.db"


def _business():
    try:
        import yaml
        return yaml.safe_load((HOME / "business.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


BIZ = _business()
BRIDGE = BIZ.get("bridge_url", "http://127.0.0.1:3000/send")
STAGES = ("cold", "warm", "hot")
STATUSES = ("active", "paused", "won", "lost", "blocked")   # blocked = the abuse guard (or an owner) silenced it
UNIT = {**{"name": BIZ.get("brand", ""), "where": "", "price": "", "listing": ""}, **(BIZ.get("page") or {}),
        "bot": "+" + str(BIZ.get("bot_phone", "")), "brand": BIZ.get("brand", ""), "admin": BIZ.get("admin_name", "Admin")}
WHO = "Pemilik"
ZONE = ZoneInfo(BIZ.get("timezone") or "Asia/Jakarta")
IDR_PER_USD = BIZ.get("idr_per_usd") or 16500


def _date(ts):
    """The business's calendar date at `ts`, as 'YYYY-MM-DD'."""
    return f"{datetime.fromtimestamp(ts, ZONE):%Y-%m-%d}"


class _Conn(sqlite3.Connection):
    def __exit__(self, *exc):                  # sqlite3's own `with` commits but leaves the connection open
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def _db():
    c = sqlite3.connect(DB, timeout=20, factory=_Conn)
    c.execute("PRAGMA journal_mode=WAL")       # the gateway, its threads and this page all write
    c.executescript("""
        CREATE TABLE IF NOT EXISTS leads(jid TEXT PRIMARY KEY, phone TEXT, name TEXT, first_ts REAL, last_in_ts REAL,
            last_out_ts REAL, stage TEXT DEFAULT 'cold', stage_ts REAL, reported TEXT DEFAULT '', followup_ts REAL,
            info TEXT, summary TEXT, cost_usd REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS msgs(jid TEXT, ts REAL, role TEXT, text TEXT);
        CREATE TABLE IF NOT EXISTS sent(ts REAL, jid TEXT, kind TEXT, ok INTEGER, err TEXT);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS trail(ts REAL, jid TEXT, who TEXT, what TEXT);
        CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, start TEXT, end TEXT, source TEXT, name TEXT,
            note TEXT, jid TEXT, created REAL);
    """)
    have = {r[1] for r in c.execute("PRAGMA table_info(leads)")}
    for col, ddl in (("status", "TEXT DEFAULT 'active'"), ("note", "TEXT"), ("instruction", "TEXT"), ("stage_lock", "INTEGER DEFAULT 0"),
                     ("strikes", "INTEGER DEFAULT 0"), ("blocked_until", "REAL"), ("flag_reason", "TEXT"), ("abuse_report_ts", "REAL"),
                     ("hidden", "INTEGER DEFAULT 0")):          # archived: kept in the database, not shown on the page
        if col not in have:
            c.execute(f"ALTER TABLE leads ADD COLUMN {col} {ddl}")
    return c


def _setting(c, k, default=""):
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r[0] if r and r[0] is not None else default


def revision():
    """Changes whenever anything the leads page shows changes: a message, an event, a lead's stage/status/summary, a
    setting or a booking. The page polls this (a few bytes) and only reloads the full data when it moves."""
    with _db() as c:
        r = c.execute("SELECT (SELECT COALESCE(MAX(rowid),0) FROM msgs), (SELECT COALESCE(MAX(rowid),0) FROM trail), "
                      "(SELECT COUNT(*) || ':' || COALESCE(SUM(LENGTH(COALESCE(summary,'')) + LENGTH(COALESCE(status,'')) "
                      "+ LENGTH(COALESCE(stage,'')) + LENGTH(COALESCE(note,'')) + LENGTH(COALESCE(instruction,''))),0) "
                      "|| ':' || COALESCE(SUM(cost_usd),0) || ':' || COALESCE(SUM(hidden),0) FROM leads), "
                      "(SELECT COALESCE(GROUP_CONCAT(v, '|'),'') FROM settings), "
                      "(SELECT COUNT(*) || ':' || COALESCE(MAX(id),0) FROM bookings)").fetchone()
    return "-".join(str(x) for x in r)


def overview():
    with _db() as c:
        rows = c.execute("SELECT l.jid, phone, name, stage, COALESCE(status,'active'), first_ts, last_in_ts, last_out_ts, reported, "
                         "followup_ts, summary, info, note, instruction, cost_usd, "
                         "(SELECT text FROM msgs m WHERE m.jid=l.jid ORDER BY ts DESC LIMIT 1), "
                         "(SELECT role FROM msgs m WHERE m.jid=l.jid ORDER BY ts DESC LIMIT 1), "
                         "(SELECT COUNT(*) FROM msgs m WHERE m.jid=l.jid), COALESCE(stage_lock,0), COALESCE(strikes,0), "
                         "blocked_until, flag_reason FROM leads l WHERE COALESCE(hidden,0)=0 "
                         "ORDER BY COALESCE(last_in_ts, first_ts) DESC").fetchall()
        settings = {"instruction": _setting(c, "instruction"), "bot_on": _setting(c, "bot_on", "1") == "1"}
        sent = c.execute("SELECT kind, COUNT(*), SUM(ok) FROM sent GROUP BY kind").fetchall()
        trail = c.execute("SELECT t.ts, t.jid, t.who, t.what, l.name, l.phone FROM trail t LEFT JOIN leads l ON l.jid=t.jid "
                          "WHERE COALESCE(l.hidden,0)=0 ORDER BY t.ts DESC LIMIT 60").fetchall()
        bookings = c.execute("SELECT id, start, end, source, name, note, jid FROM bookings WHERE end>=? ORDER BY start",
                             (_date(time.time() - 30 * 86400),)).fetchall()
    keys = ("jid", "phone", "name", "stage", "status", "first_ts", "last_in_ts", "last_out_ts", "reported", "followup_ts",
            "summary", "info", "note", "instruction", "cost_usd", "last_text", "last_role", "n_msgs", "stage_lock",
            "strikes", "blocked_until", "flag_reason")
    leads = []
    for r in rows:
        d = dict(zip(keys, r))
        d["info"] = json.loads(d["info"]) if d["info"] else {}
        d["last_text"] = " ".join((d["last_text"] or "").split())[:160]   # the list shows one line anyway
        d["waiting"] = d["last_role"] == "prospect"            # their message is the newest: someone owes a reply
        if d["status"] == "blocked" and d["blocked_until"] and d["blocked_until"] < time.time():
            d["status"] = "active"                             # the 24 h block ran out; the plugin clears it on their next message
        leads.append(d)
    return {"unit": UNIT, "settings": settings, "leads": leads, "now": time.time(), "rev": revision(),
            "bookings": [dict(zip(("id", "start", "end", "source", "name", "note", "jid"), b)) for b in bookings],
            "sent": {k: {"n": n, "ok": ok or 0} for k, n, ok in sent},
            "cost_idr": round(sum(l["cost_usd"] or 0 for l in leads) * IDR_PER_USD), "today": _date(time.time()),
            "trail": [{"ts": t, "jid": j, "who": w, "what": x, "name": n, "phone": p} for t, j, w, x, n, p in trail]}


def lead(jid):
    with _db() as c:
        if not c.execute("SELECT 1 FROM leads WHERE jid=?", (jid,)).fetchone():
            return None
        msgs = c.execute("SELECT ts, role, text FROM msgs WHERE jid=? ORDER BY ts", (jid,)).fetchall()
        trail = c.execute("SELECT ts, who, what FROM trail WHERE jid=? ORDER BY ts", (jid,)).fetchall()
        sent = c.execute("SELECT ts, kind, ok, err FROM sent WHERE jid=? ORDER BY ts", (jid,)).fetchall()
    return {"msgs": [{"ts": t, "role": r, "text": x} for t, r, x in msgs],
            "trail": [{"ts": t, "who": w, "what": x} for t, w, x in trail],
            "sent": [{"ts": t, "kind": k, "ok": bool(o), "err": e} for t, k, o, e in sent]}


def save_settings(body):
    with _db() as c:
        if "instruction" in body:
            c.execute("INSERT OR REPLACE INTO settings VALUES ('instruction', ?)", (str(body["instruction"])[:1500].strip(),))
            c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), "", WHO,
                      "arahan umum diubah: " + (str(body["instruction"]).strip()[:160] or "(dikosongkan)")))
        if "bot_on" in body:
            on = bool(body["bot_on"])
            c.execute("INSERT OR REPLACE INTO settings VALUES ('bot_on', ?)", ("1" if on else "0",))
            c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), "", WHO, f"admin otomatis {'dinyalakan' if on else 'dimatikan'}"))
    return {"ok": True}


def update_lead(body):
    jid = body.get("jid")
    words = {"active": "dikembalikan ke admin", "paused": "diambil alih pemilik (admin diam)", "won": "ditandai DEAL",
             "lost": "ditandai batal", "blocked": "diblokir manual (tidak dibalas, tanpa biaya AI)"}
    with _db() as c:
        if not jid or not c.execute("SELECT 1 FROM leads WHERE jid=?", (jid,)).fetchone():
            return None
        log = lambda what: c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), jid, WHO, what))
        old_note, old_instr = c.execute("SELECT COALESCE(note,''), COALESCE(instruction,'') FROM leads WHERE jid=?", (jid,)).fetchone()
        if "note" in body and str(body["note"])[:2000] == old_note:
            body = {k: v for k, v in body.items() if k != "note"}              # unchanged: no trail entry
        if "instruction" in body and str(body["instruction"])[:1000].strip() == old_instr:
            body = {k: v for k, v in body.items() if k != "instruction"}
        if body.get("stage") in STAGES:
            c.execute("UPDATE leads SET stage=?, stage_ts=?, stage_lock=1 WHERE jid=?", (body["stage"], time.time(), jid))
            log(f"tahap diubah manual ke {body['stage'].upper()} (AI tidak mengubahnya lagi)")
        if body.get("status") in STATUSES:
            c.execute("UPDATE leads SET status=? WHERE jid=?", (body["status"], jid))
            if body["status"] == "blocked":          # a manual block has no end; the guard's own blocks last 24 h
                c.execute("UPDATE leads SET blocked_until=NULL WHERE jid=?", (jid,))
            elif body["status"] == "active":         # unblocking also forgives the strikes
                c.execute("UPDATE leads SET strikes=0, blocked_until=NULL WHERE jid=?", (jid,))
            log(words[body["status"]])
        if "note" in body:
            c.execute("UPDATE leads SET note=? WHERE jid=?", (str(body["note"])[:2000], jid))
            log("catatan diubah")
        if "instruction" in body:
            text = str(body["instruction"])[:1000].strip()
            c.execute("UPDATE leads SET instruction=? WHERE jid=?", (text, jid))
            log("arahan untuk chat ini: " + (text[:160] or "(dikosongkan)"))
        if "name" in body:
            c.execute("UPDATE leads SET name=? WHERE jid=?", (str(body["name"])[:80], jid))
    return {"ok": True}


def booking(body):
    """Add or remove a booked stay. The admin reads these (dates only) to tell prospects what is taken."""
    import datetime as dt
    with _db() as c:
        if body.get("action") == "delete":
            try:
                bid = int(body.get("id") or 0)
            except (ValueError, TypeError, OverflowError):
                return None
            r = c.execute("SELECT start, end, source FROM bookings WHERE id=?", (bid,)).fetchone()
            if not r:
                return None
            c.execute("DELETE FROM bookings WHERE id=?", (bid,))
            c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), "", "Pemilik", f"booking {r[0]} s/d {r[1]} ({r[2]}) dihapus"))
            return {"ok": True}
        try:
            s, e = dt.date.fromisoformat(str(body.get("start"))), dt.date.fromisoformat(str(body.get("end")))
        except ValueError:
            return None
        if e < s:
            return None
        src = str(body.get("source") or "lain")[:30]
        jid = body.get("jid") or None
        clash = c.execute("SELECT start, end, source FROM bookings WHERE start<? AND end>?", (e.isoformat(), s.isoformat())).fetchall()
        c.execute("INSERT INTO bookings(start, end, source, name, note, jid, created) VALUES (?,?,?,?,?,?,?)",
                  (s.isoformat(), e.isoformat(), src, str(body.get("name") or "")[:80], str(body.get("note") or "")[:300], jid, time.time()))
        c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), jid or "", "Pemilik", f"booking {s} s/d {e} dicatat ({src})"))
    return {"ok": True, "clash": [f"{a} s/d {b} ({x})" for a, b, x in clash]}


def send_owner(body):
    """The owner writes to the prospect from the page; it goes out from the bot number like the admin's replies."""
    jid, text = body.get("jid"), str(body.get("text") or "").strip()
    if not jid or not text or len(text) > 3000:
        return None
    with _db() as c:
        if not c.execute("SELECT 1 FROM leads WHERE jid=?", (jid,)).fetchone():
            return None
    ok, err = False, None
    try:
        req = urllib.request.Request(BRIDGE, json.dumps({"chatId": jid, "message": text}).encode(), {"Content-Type": "application/json"})
        r = json.loads(urllib.request.urlopen(req, timeout=30).read() or b"{}")
        ok, err = bool(r.get("success", True)) and not r.get("error"), r.get("error")
    except Exception as e:
        err = repr(e)[:200]
    with _db() as c:
        c.execute("INSERT INTO sent VALUES (?,?,?,?,?)", (time.time(), jid, "owner", int(ok), err))
        if ok:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, time.time(), "owner", text))
            c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), jid, WHO, "kirim pesan dari halaman leads"))
    return {"ok": ok, "error": err}
