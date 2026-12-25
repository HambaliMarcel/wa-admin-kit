"""The hooks around one reply: what the model is told, what gets sent and when."""
import json
import random
import threading
import time
from datetime import timedelta

from . import base
from .base import (CFG, HARI, PEAK, TZ, _clean_name, _db, _env, _local, _lock, _phone_of, _safe, _setting, _timers,
                   _trail, _whatsapp_dm, log)
from .bookings import CALENDARS, _peaks, upcoming_bookings
from .followups import _start_loop
from .funnel import classify
from .voice import _paragraphs, _polish, _reply_lang, _style, _voiced, with_voice

CLASSIFY_AFTER_S = 90


# --- hooks -----------------------------------------------------------------------------------------------
def on_llm_request(request=None, **kwargs):
    """This profile never has tools, whatever the config says; and a Sonnet admin writes in its own voice."""
    if not request:
        return None
    req = {k: v for k, v in request.items() if k not in ("tools", "tool_choice", "parallel_tool_calls")}
    req = with_voice(req)
    if req == request:
        return None
    return {"request": req, "source": "wa-admin", "reason": "WhatsApp admin: no tools, own voice"}


def on_pre_tool_call(tool_name="", **kwargs):
    return {"action": "block", "message": f"Tool '{tool_name}' is not available for the WhatsApp admin."}


def on_pre_llm_call(user_message=None, platform="", sender_id="", **kwargs):
    _start_loop()
    if not _whatsapp_dm():
        return None
    jid = _env("HERMES_SESSION_CHAT_ID") or sender_id
    if not jid:
        return None
    now = time.time()
    text = user_message if isinstance(user_message, str) else json.dumps(user_message, ensure_ascii=False)[:2000]
    phone = _phone_of(jid, sender_id, _env("HERMES_SESSION_USER_ID"), _env("HERMES_SESSION_USER_ID_ALT"))
    name = _clean_name(_env("HERMES_SESSION_USER_NAME"))
    with _lock, _db() as c:
        new = c.execute("SELECT 1 FROM leads WHERE jid=?", (jid,)).fetchone() is None
        c.execute("INSERT INTO leads(jid, phone, name, first_ts, last_in_ts, stage, stage_ts) VALUES (?,?,?,?,?, 'cold', ?) "
                  "ON CONFLICT(jid) DO UPDATE SET last_in_ts=excluded.last_in_ts, "
                  "phone=COALESCE(NULLIF(excluded.phone,''), leads.phone), name=COALESCE(NULLIF(excluded.name,''), leads.name)",
                  (jid, phone, name, now, now, now))
        c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, now, "prospect", text[:4000]))
        _inbound[jid] = now
        if new:
            _trail(c, jid, "system", "lead baru masuk")
        status, instr, last_out = c.execute("SELECT status, instruction, last_out_ts FROM leads WHERE jid=?", (jid,)).fetchone()
        general, bot_on = _setting(c, "instruction"), _setting(c, "bot_on", "1") == "1"
        # what the owner (from the leads page) or the follow-up said in this chat since the admin last answered:
        # those messages never went through the agent, so its own history doesn't have them
        extra = c.execute("SELECT ts, role, text FROM msgs WHERE jid=? AND role IN ('owner', 'follow-up') AND ts>? ORDER BY ts",
                          (jid, last_out or 0)).fetchall()
    notes = []
    if general:
        notes.append(f"Arahan pemilik untuk semua chat: {general}")
    if instr:
        notes.append(f"Arahan pemilik khusus untuk chat ini: {instr}")
    for ts, role, x in extra:
        notes.append(f"Pesan {'dari pemilik' if role == 'owner' else 'follow-up otomatis'} yang sudah terkirim ke penanya "
                     f"({_local(ts):%d/%m %H:%M}): {x}")
    # date sense for availability and the "owner answers in the morning" rule, and the booked dates
    t = _local(now)
    notes.append(f"Sekarang {HARI[t.weekday()]}, "
                 f"{t:%d-%m-%Y %H:%M} {TZ}" + (" (malam: urusan yang butuh pemilik dijawab pemilik besok pagi)"
                                              if t.hour >= 23 or t.hour < 6 else ""))
    # weekday slips in round 5 ("check-out Senin... eh Minggu 9 Nov"): hand it the next days instead of making it count
    days = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"]
    notes.append("Kalender: " + ", ".join(f"{days[d.weekday()]} {d:%d/%m}" for d in (t + timedelta(i) for i in range(14))))
    peaks = _peaks()
    if PEAK.get("enabled"):
        notes.append(f"Periode PEAK ({PEAK.get('note') or 'harga peak'}): " +
                 ("; ".join(f"{p['start'][8:]}/{p['start'][5:7]}-{p['end'][8:]}/{p['end'][5:7]}/{p['end'][:4]} ({p['name']}), "
                            f"malam peak {p['nights'][0][8:]}/{p['nights'][0][5:7]} s/d {p['nights'][-1][8:]}/{p['nights'][-1][5:7]}"
                            for p in peaks) if peaks else "tidak ada dalam 4 bulan ke depan"))
    booked = upcoming_bookings()
    if booked or PEAK.get("enabled") or CALENDARS:
        notes.append("Tanggal yang SUDAH terisi (jangan ditawarkan; di hari check-out tamu baru sudah bisa check-in): "
                     + ("; ".join(booked) if booked else "belum ada yang tercatat"))
    lang = _reply_lang(jid, instr)
    if lang != "Indonesia":
        notes.append(f"BAHASA BALASAN: {lang} - seluruh jawaban pakai bahasa ini, jangan dicampur bahasa Indonesia")
    return {"context": "[Catatan internal untuk asisten admin, jangan dikutip atau disebut ke penanya]\n- " + "\n- ".join(notes)}


def on_transform_llm_output(response_text="", **kwargs):
    if not _whatsapp_dm() or not response_text:
        return None
    jid = _env("HERMES_SESSION_CHAT_ID")
    if not jid:
        return None
    # silence (take-over, admin off, blocked) happens before the agent, in dispatch_check: a silence marker here
    # would only make the gateway send its own warning to the prospect
    if response_text.strip().strip(".*").upper() in ("NO_REPLY", "[SILENT]", "SILENT"):
        return None
    with _lock, _db() as c:
        earlier = [x for (x,) in c.execute("SELECT text FROM msgs WHERE jid=? AND role IN ('admin','owner','follow-up') "
                                           "ORDER BY ts DESC LIMIT 12", (jid,))]
        chat = c.execute("SELECT role, text FROM msgs WHERE jid=? AND role IN ('prospect','admin','owner','follow-up') "
                         "ORDER BY ts DESC LIMIT 14", (jid,)).fetchall()[::-1]
        info, instr = c.execute("SELECT info, instruction FROM leads WHERE jid=?", (jid,)).fetchone() or (None, None)
    try:
        name = (json.loads(info or "{}").get("name") or "").strip()
    except ValueError:
        name = ""
    if jid in _voiced:                       # Sonnet already wrote it in the persona's voice: polish only
        _voiced.discard(jid)
        parts = _paragraphs(response_text)
    else:
        parts = _style(jid, response_text, chat, earlier, name, _reply_lang(jid, instr)) or _paragraphs(response_text)
    parts = _polish(parts, earlier)
    if parts:
        _human_pause(jid, parts[0])          # logged after it, so the chat log has the time the reply went out
        with _lock, _db() as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, time.time(), "admin", "\n\n".join(parts)[:4000]))
            c.execute("UPDATE leads SET last_out_ts=? WHERE jid=?", (time.time(), jid))
    else:
        log.warning("wa-admin: the model wrote nothing sendable for %s, nothing sent", jid)
    # judge the lead once the chat pauses: every reply in a quick back-and-forth re-reading a growing transcript
    # cost ~Rp7 each in the first real test (Rp106 for 16 messages)
    with _lock:
        old = _timers.pop(jid, None)
        if old:
            old.cancel()
        t = threading.Timer(CLASSIFY_AFTER_S, _safe, (classify, jid))
        t.daemon = True
        _timers[jid] = t
        t.start()
    if not parts:
        return " "          # the gateway ignores "" and would send the draft; WhatsApp sends nothing for a blank
    _send_rest(jid, parts[1:])
    return parts[0]


# Owner feedback, 2026-11-02: an answer two seconds after the question, even at 2 a.m., reads as a bot. The first
# bubble waits a human-ish while (counted from when their message came in, so model time is part of it), with
# WhatsApp's "typing..." showing; a bit longer at night.
HUMAN_DELAY = bool(CFG.get("human_delay", True))
_inbound = {}


def _human_pause(jid, first):
    if not HUMAN_DELAY:
        return
    night = not 6 <= _local().hour < 23
    target = random.uniform(15, 45) if night else random.uniform(8, 25)
    target += min(len(first) / 25, 6)                        # a longer first bubble takes longer to type
    wait = target - (time.time() - _inbound.pop(jid, time.time()))
    while wait > 0:
        base._typing(jid)
        step = min(wait, 8)
        time.sleep(step)
        wait -= step


def _send_rest(jid, parts):
    """Chat like a person: the gateway sends the first bubble; the rest follow here, each after a pause that fits
    its length, with WhatsApp's "typing..." showing. Owner feedback, 2026-11-02: jeda acak sesuai panjang teks."""
    if not parts:
        return

    def rest():
        for p in parts:
            time.sleep(random.uniform(0.4, 1.0))                    # a beat before starting to type
            base._typing(jid)
            time.sleep(min(max(len(p) / random.uniform(7, 11), 1.2), 6.5))
            base.send(jid, p, "bubble")
    threading.Thread(target=rest, daemon=True).start()
