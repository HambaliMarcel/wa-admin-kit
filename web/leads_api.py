"""The leads page's data: reads and edits the wa-admin plugin's leads.db, and sends the owner's own messages through
the same local WhatsApp bridge. Whatever is set here (stage, take-over, per-lead and general instructions, admin
on/off) the plugin reads on the prospect's next message.

WA_ADMIN_HOME points at the admin profile folder (the one with business.yaml and leads.db).
"""
import csv
import io
import json
import os
import re
import statistics
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

# the schema of business.yaml and leads.db and the calendar format are the plugin's
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hermes" / "admin-profile" / "plugins" / "wa-admin"))
import bizconfig
import ical
import storage
from storage import setting as _setting, trail as _trail

HERMES = Path(os.environ.get("HERMES_HOME") or Path.home() / ("AppData/Local/hermes" if os.name == "nt" else ".hermes"))
HOME = Path(os.environ.get("WA_ADMIN_HOME") or HERMES / "profiles" / "admin")
DB = HOME / "leads.db"

BIZ, _errors, _warnings = bizconfig.load(HOME / "business.yaml")
PROBLEMS = _errors + _warnings
BRIDGE = BIZ.get("bridge_url", "http://127.0.0.1:3000/send")
STAGES = ("cold", "warm", "hot")
STATUSES = ("active", "paused", "won", "lost", "blocked")   # blocked = the abuse guard (or an owner) silenced it
UNIT = {**{"name": BIZ.get("brand", ""), "where": "", "price": "", "listing": ""}, **(BIZ.get("page") or {}),
        "bot": "+" + str(BIZ.get("bot_phone", "")), "brand": BIZ.get("brand", ""), "admin": BIZ.get("admin_name", "Admin")}
WHO = "Pemilik"
ZONE = bizconfig.zone(BIZ.get("timezone"))
IDR_PER_USD = BIZ.get("idr_per_usd") or bizconfig.IDR_PER_USD
CC = BIZ.get("country_code") or "62"
OWNERS = tuple(o["phone"] for o in BIZ.get("owners") or [])
CALENDARS = [c["name"] for c in BIZ.get("calendars") or []]
DEAL_FIELDS = (BIZ.get("deal") or {}).get("fields") or bizconfig.DEAL_FIELDS


def _date(ts):
    """The business's calendar date at `ts`, as 'YYYY-MM-DD'."""
    return f"{datetime.fromtimestamp(ts, ZONE):%Y-%m-%d}"


def _db():
    return storage.connect(DB)


def _status(status, blocked_until):
    """The 24 h block ran out: the plugin clears it on their next message."""
    return "active" if status == "blocked" and blocked_until and blocked_until < time.time() else status


def revision():
    """Changes whenever anything the leads page shows changes: a message, an event, a lead's stage/status/summary, a
    setting or a booking. The page polls this (a few bytes) and only reloads the full data when it moves."""
    with _db() as c:
        r = c.execute("SELECT (SELECT COALESCE(MAX(rowid),0) FROM msgs), (SELECT COALESCE(MAX(rowid),0) FROM trail), "
                      "(SELECT COUNT(*) || ':' || COALESCE(SUM(LENGTH(COALESCE(summary,'')) + LENGTH(COALESCE(status,'')) "
                      "+ LENGTH(COALESCE(stage,'')) + LENGTH(COALESCE(note,'')) + LENGTH(COALESCE(instruction,''))),0) "
                      "|| ':' || COALESCE(SUM(cost_usd),0) || ':' || COALESCE(SUM(hidden),0) FROM leads), "
                      "(SELECT COALESCE(GROUP_CONCAT(v, '|'),'') FROM settings), "
                      "(SELECT COUNT(*) || ':' || COALESCE(MAX(id),0) || ':' || TOTAL(julianday(start) + 7 * julianday(end)) FROM bookings), "
                      "(SELECT COALESCE(GROUP_CONCAT(last_try || COALESCE(error,'')),'') FROM calendars)").fetchone()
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
        bookings = c.execute("SELECT id, start, end, source, name, note, jid, uid IS NOT NULL FROM bookings WHERE end>=? "
                             "ORDER BY start", (_date(time.time() - 30 * 86400),)).fetchall()
        read = {r[0]: r[1:] for r in c.execute("SELECT name, last_try, last_ok, error FROM calendars")}
        ahead = dict(c.execute("SELECT source, COUNT(*) FROM bookings WHERE uid IS NOT NULL AND end>? GROUP BY source",
                               (_date(time.time()),)))
    keys = ("jid", "phone", "name", "stage", "status", "first_ts", "last_in_ts", "last_out_ts", "reported", "followup_ts",
            "summary", "info", "note", "instruction", "cost_usd", "last_text", "last_role", "n_msgs", "stage_lock",
            "strikes", "blocked_until", "flag_reason")
    leads = []
    for r in rows:
        d = dict(zip(keys, r))
        d["info"] = json.loads(d["info"]) if d["info"] else {}
        d["last_text"] = " ".join((d["last_text"] or "").split())[:160]   # the list shows one line anyway
        d["waiting"] = d["last_role"] == "prospect"            # their message is the newest: someone owes a reply
        d["status"] = _status(d["status"], d["blocked_until"])
        leads.append(d)
    return {"unit": UNIT, "settings": settings, "leads": leads, "now": time.time(), "rev": revision(),
            "deal_fields": {key: label for key, (label, _) in DEAL_FIELDS.items()},
            "bookings": [{**dict(zip(("id", "start", "end", "source", "name", "note", "jid"), b)), "synced": bool(b[7])}
                         for b in bookings],
            "calendars": [{"name": n, "bookings": ahead.get(n, 0),
                           **dict(zip(("last_try", "last_ok", "error"), read.get(n, (None, None, ""))))} for n in CALENDARS],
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
            _trail(c, "", WHO, "arahan umum diubah: " + (str(body["instruction"]).strip()[:160] or "(dikosongkan)"))
        if "bot_on" in body:
            on = bool(body["bot_on"])
            c.execute("INSERT OR REPLACE INTO settings VALUES ('bot_on', ?)", ("1" if on else "0",))
            _trail(c, "", WHO, f"admin otomatis {'dinyalakan' if on else 'dimatikan'}")
    return {"ok": True}


def update_lead(body):
    jid = body.get("jid")
    words = {"active": "dikembalikan ke admin", "paused": "diambil alih pemilik (admin diam)", "won": "ditandai DEAL",
             "lost": "ditandai batal", "blocked": "diblokir manual (tidak dibalas, tanpa biaya AI)"}
    with _db() as c:
        if not jid or not c.execute("SELECT 1 FROM leads WHERE jid=?", (jid,)).fetchone():
            return None
        log = lambda what: _trail(c, jid, WHO, what)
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
    """Add or remove a booked stay (end = check-out day). The admin reads these (dates only) to tell prospects what
    is taken. A stay that overlaps another one is refused."""
    with _db() as c:
        if body.get("action") == "delete":
            try:
                bid = int(body.get("id") or 0)
            except (ValueError, TypeError, OverflowError):
                return None
            r = c.execute("SELECT start, end, source, uid FROM bookings WHERE id=?", (bid,)).fetchone()
            if not r:
                return None
            if r[3] is not None:
                return {"ok": False, "error": f"Booking ini dari kalender {r[2]}, batalkan atau ubah di sana"}
            c.execute("DELETE FROM bookings WHERE id=?", (bid,))
            _trail(c, "", WHO, f"booking {r[0]} s/d {r[1]} ({r[2]}) dihapus")
            return {"ok": True}
        try:
            s, e = date.fromisoformat(str(body.get("start"))), date.fromisoformat(str(body.get("end")))
        except ValueError:
            return None
        if e <= s:
            return None
        src = str(body.get("source") or "lain")[:30]
        jid = body.get("jid") or None
        c.execute("BEGIN IMMEDIATE")             # so that two requests can't both find the dates free
        clash = c.execute("SELECT id, start, end, source, name, uid IS NOT NULL FROM bookings WHERE start<? AND end>? "
                          "ORDER BY start", (e.isoformat(), s.isoformat())).fetchall()
        if clash:
            day = lambda d: f"{d[8:10]}/{d[5:7]}/{d[:4]}"
            return {"ok": False, "error": "Bentrok dengan booking " + ", ".join(f"{day(a)} s/d {day(b)} ({x})" for _, a, b, x, _, _ in clash),
                    "clash": [{"id": i, "start": a, "end": b, "source": x, "name": n, "synced": bool(u)}
                              for i, a, b, x, n, u in clash]}
        c.execute("INSERT INTO bookings(start, end, source, name, note, jid, created) VALUES (?,?,?,?,?,?,?)",
                  (s.isoformat(), e.isoformat(), src, str(body.get("name") or "")[:80], str(body.get("note") or "")[:300], jid, time.time()))
        _trail(c, jid or "", WHO, f"booking {s} s/d {e} dicatat ({src})")
    return {"ok": True}


def bookings_feed():
    """The owners' own bookings as an iCal file, for Airbnb and the like to block those nights. No names, and nothing
    that came from a calendar (it would be sent back to where it came from)."""
    with _db() as c:
        rows = c.execute("SELECT id, created, start, end FROM bookings WHERE uid IS NULL AND end>start AND end>? ORDER BY start",
                         (_date(time.time() - 30 * 86400),)).fetchall()
    return ical.feed([(f"{i}-{int(made or 0)}@wa-admin", s, e) for i, made, s, e in rows], time.time()).encode()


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
            _trail(c, jid, WHO, "kirim pesan dari halaman leads")
    return {"ok": ok, "error": err}


# --- numbers, export, search -----------------------------------------------------------------------------
def _ratio(part, whole):
    return round(part / whole, 3) if whole else None


def stats(days=30):
    """The leads that first wrote in the last `days` days (test and hidden ones left out): how far they got, how
    fast they were answered and what they cost; and the nights booked in this and the next two months."""
    now = datetime.now(ZONE)
    first_day = now.date() - timedelta(days - 1)
    since = datetime.combine(first_day, datetime.min.time(), ZONE).timestamp()
    months = [date(now.year + (now.month - 1 + i) // 12, (now.month - 1 + i) % 12 + 1, 1) for i in range(4)]
    with _db() as c:
        rows = c.execute(
            "SELECT l.jid, l.phone, l.note, l.first_ts, l.stage, l.reported, l.booking_ts, l.status, l.cost_usd, "
            "(SELECT MIN(ts) FROM msgs r WHERE r.jid=l.jid AND r.ts>=p.ts AND r.role IN ('admin','owner','follow-up')) - p.ts "
            "FROM leads l LEFT JOIN (SELECT jid, MIN(ts) AS ts FROM msgs WHERE role='prospect' GROUP BY jid) p ON p.jid=l.jid "
            "WHERE COALESCE(l.hidden,0)=0 AND l.first_ts>=?", (since,)).fetchall()
        booked = c.execute("SELECT start, end FROM bookings WHERE end>? AND start<?",
                           (months[0].isoformat(), months[3].isoformat())).fetchall()
    per_day = {(first_day + timedelta(i)).isoformat(): 0 for i in range(days)}
    levels, waits, cost = [], [], 0.0
    for jid, phone, note, first_ts, stage, reported, booking_ts, status, usd, wait in rows:
        if storage.is_test(jid, phone, note, OWNERS):
            continue
        day = _date(first_ts)
        per_day[day] = per_day.get(day, 0) + 1
        # each step includes the ones after it, so a won lead also counts as warm, hot and deal
        levels.append(max(STAGES.index(stage) if stage in STAGES else 0, STAGES.index(reported) if reported in STAGES else 0,
                          3 if booking_ts else 0, 4 if status == "won" else 0))
        cost += usd or 0
        if wait is not None:
            waits.append(wait)
    funnel = {name: sum(1 for x in levels if x >= i) for i, name in enumerate(("new", "warm", "hot", "deal", "won"))}
    nights = set()                        # a set: two calendars often hold the same night
    for start, end in booked:
        night = max(date.fromisoformat(start), months[0])
        while night < min(date.fromisoformat(end), months[3]):
            nights.add(night)
            night += timedelta(1)
    total = cost * IDR_PER_USD
    return {"days": days, "from": first_day.isoformat(), "to": now.date().isoformat(),
            "new_per_day": [{"date": d, "leads": n} for d, n in sorted(per_day.items())],
            "funnel": funnel,
            "conversion": {f"{a}_to_{b}": _ratio(funnel[b], funnel[a])
                           for a, b in (("new", "warm"), ("warm", "hot"), ("hot", "deal"), ("deal", "won"))},
            "first_reply_median_s": round(statistics.median(waits)) if waits else None,
            "cost_idr": {"total": round(total), "per_lead": round(total / funnel["new"]) if funnel["new"] else None,
                         "per_won": round(total / funnel["won"]) if funnel["won"] else None},
            "nights_booked": [{"month": f"{m:%Y-%m}", "nights": sum(1 for n in nights if (n.year, n.month) == (m.year, m.month)),
                               "days": (months[i + 1] - m).days} for i, m in enumerate(months[:3])]}


def _cell(value):
    """A spreadsheet runs a cell that starts like a formula, and a prospect chooses their own display name."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r", "\n")) else text


def export_csv(days=None, stage="", status=""):
    """The leads as CSV (UTF-8 with BOM, for Excel), or None for an unknown stage or status. `days` keeps those
    with a message from the prospect in that many days."""
    if stage not in ("", *STAGES) or status not in ("", *STATUSES):
        return None
    since = time.time() - days * 86400 if days else 0
    with _db() as c:
        rows = c.execute(
            "SELECT l.jid, l.name, l.phone, l.note, l.stage, COALESCE(l.status,'active'), l.blocked_until, l.summary, l.info, "
            "l.cost_usd, COALESCE(m.first, l.first_ts), COALESCE(m.last, l.last_in_ts) FROM leads l "
            "LEFT JOIN (SELECT jid, MIN(ts) AS first, MAX(ts) AS last FROM msgs GROUP BY jid) m ON m.jid=l.jid "
            "WHERE COALESCE(l.hidden,0)=0 AND COALESCE(l.last_in_ts, l.first_ts, 0)>=? "
            "ORDER BY COALESCE(l.last_in_ts, l.first_ts) DESC", (since,)).fetchall()
    fields = [("needs", "Kebutuhan"), ("duration", "Durasi"), ("move_in", "Masuk"), ("people", "Orang"), ("survey", "Survei"),
              ("price_talk", "Harga/nego"), ("next_step", "Langkah"), ("source", "Tau dari"), ("lang", "Bahasa")]
    fields += [(key, f"Deal: {label}") for key, (label, _) in DEAL_FIELDS.items()]
    when = lambda ts: f"{datetime.fromtimestamp(ts, ZONE):%Y-%m-%d %H:%M}" if ts else ""
    out = io.StringIO()
    write = csv.writer(out).writerow
    write(_cell(x) for x in ["Nama", "Telepon", "Tahap", "Status", "Chat pertama", "Pesan terakhir", "Ringkasan",
                             *[label for _, label in fields], "Biaya AI (Rp)"])
    for jid, name, phone, note, lead_stage, lead_status, until, summary, info, usd, first, last in rows:
        lead_status = _status(lead_status, until)
        if (storage.is_test(jid, phone, note, OWNERS) or stage not in ("", lead_stage)
                or status not in ("", lead_status)):
            continue
        info = json.loads(info) if info else {}
        phone = phone or ""
        if phone.startswith(CC):           # with a space Excel keeps it as text instead of 6.28E+12
            phone = f"{CC} {phone[len(CC):]}"
        write(_cell(x) for x in [name, phone, lead_stage, lead_status, when(first), when(last), summary,
                                 *[info.get(key) for key, _ in fields], round((usd or 0) * IDR_PER_USD)])
    return out.getvalue().encode("utf-8-sig")


def _snippet(text, q):
    text = " ".join((text or "").split())
    start = max(text.lower().find(q.lower()) - 40, 0)
    cut = text[start:start + 120]
    return ("..." if start else "") + cut + ("..." if start + 120 < len(text) else "")


def search(q):
    """Leads whose name, number or messages contain `q`, newest first, at most 50."""
    q = q.strip()[:100]
    if not q:
        return {"results": []}
    like = "%" + re.sub(r"([\\%_])", r"\\\1", q) + "%"
    digits = re.sub(r"[\s+().-]", "", q)
    number = None
    if digits.isdigit() and len(digits) >= 4:             # "0812-3456" is stored as 628123456
        number = f"%{CC + digits[1:] if digits.startswith('0') else digits}%"
    with _db() as c:
        rows = c.execute(
            "SELECT l.jid, l.name, l.phone, l.stage, COALESCE(l.status,'active'), l.blocked_until, h.ts, h.role, h.text "
            "FROM leads l LEFT JOIN (SELECT jid, MAX(ts) AS ts, role, text FROM msgs WHERE text LIKE ?1 ESCAPE '\\' "
            "GROUP BY jid) h ON h.jid=l.jid "
            "WHERE COALESCE(l.hidden,0)=0 AND (h.jid IS NOT NULL OR l.name LIKE ?1 ESCAPE '\\' OR l.phone LIKE ?2) "
            "ORDER BY COALESCE(h.ts, l.last_in_ts, l.first_ts) DESC LIMIT 50", (like, number)).fetchall()
        results = []
        for jid, name, phone, stage, status, until, ts, role, text in rows:
            if ts is None:                # found by name or number: show the latest message
                ts, role, text = c.execute("SELECT ts, role, text FROM msgs WHERE jid=? ORDER BY ts DESC LIMIT 1",
                                           (jid,)).fetchone() or (None, None, "")
            results.append({"jid": jid, "name": name, "phone": phone, "stage": stage, "status": _status(status, until),
                            "ts": ts, "role": role, "snippet": _snippet(text, q)})
    return {"results": results}
