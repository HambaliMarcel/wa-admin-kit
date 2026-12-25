"""The background loop: follow-ups after silence and the morning jobs."""
import json
import os
import random
import re
import sys
import threading
import time

from . import base
from .base import (ADMIN_NAME, BROKEN, CFG, DB, HARI, HOME, OWNERS, PAGE, TZ, _db, _env, _local, _lock, _safe, _setting,
                   _trail, is_test, log)
from .bookings import _peaks, sync_calendars, upcoming_bookings
from .models import ADMIN_MODEL, _ask
from .voice import _paragraphs, _polish, _reply_lang, _voiced, with_voice

GATEWAY_CHECK_S = 30
SYNC_EVERY_S = 30 * 60
FOLLOW_AFTER_S = 24 * 3600
FOLLOW2_AFTER_S = 48 * 3600                # the day-3 nudge, warm/hot only
FOLLOW_TEXT = (CFG.get("follow_up") or {}).get("text_id", "Halo Kak, masih ada yang bisa aku bantu? Kabarin aja ya")
FOLLOW_TEXT_EN = (CFG.get("follow_up") or {}).get("text_en", "Hi, just checking in - anything else I can help with?")


def start_with_gateway():
    """For register(). Plugins can be registered before Hermes has marked the process as the gateway, so look a
    little later; a command line run of Hermes is never marked and gets no loop."""
    t = threading.Timer(GATEWAY_CHECK_S, lambda: os.environ.get("_HERMES_GATEWAY") == "1" and _start_loop())
    t.daemon = True
    t.start()


def _start_loop():
    """One background loop per gateway process, started with the gateway or on the first turn this profile serves.
    owner-guard loads the plugin a second time under another module name, so the claim lives on `sys`, not in this
    module."""
    if BROKEN:
        return
    t = threading.Thread(target=_follow_loop, daemon=True, name="wa-admin-followup")
    if vars(sys).setdefault(f"_wa_admin_followup:{DB}", t) is t:
        t.start()


def _follow_loop():
    time.sleep(10)
    next_sync = 0
    while True:
        if time.time() >= next_sync:                       # soon after start, then every half hour
            _safe(sync_calendars)
            next_sync = time.time() + SYNC_EVERY_S
        time.sleep(300)
        _safe(follow_up_due)
        _safe(morning_due)


def _lang(c, jid):
    """The follow-up's language: Indonesian unless the owners' instruction for this lead or the classifier says
    otherwise (owner feedback, 2026-11-01: a Singaporean writing translated Indonesian should get English)."""
    instr, info = c.execute("SELECT COALESCE(instruction,''), COALESCE(info,'{}') FROM leads WHERE jid=?", (jid,)).fetchone()
    if re.search(r"english|inggris|singlish|manglish", instr, re.I):
        return "en"
    try:
        return (json.loads(info).get("lang") or "id").lower()[:2]
    except ValueError:
        return "id"


def follow_up_due(now=None):
    """24 h after the admin's last reply with no answer: one follow-up written for this chat. Two days after that, a
    second one, only for warm/hot leads. Owner feedback, 2026-11-02: the fixed text read like a mass blast."""
    now = now or time.time()
    if not 8 <= _local(now).hour < 21:                    # nobody wants a "masih minat kak?" at 1 a.m.
        return []
    with _lock, _db() as c:
        if _setting(c, "bot_on", "1") != "1":
            return []
        first = c.execute("SELECT jid FROM leads WHERE followup_ts IS NULL AND COALESCE(status,'active')='active' "
                          "AND last_out_ts IS NOT NULL AND last_out_ts>=COALESCE(last_in_ts,0) AND ?-last_out_ts>=? "
                          "AND ?-COALESCE(morning_ts,0)>=?", (now, FOLLOW_AFTER_S, now, 12 * 3600)).fetchall()
        second = c.execute("SELECT jid FROM leads WHERE followup_ts IS NOT NULL AND followup2_ts IS NULL AND stage IN ('warm','hot') "
                           "AND COALESCE(status,'active')='active' AND COALESCE(last_in_ts,0)<followup_ts AND ?-followup_ts>=?",
                           (now, FOLLOW2_AFTER_S)).fetchall()
    done = []
    for (jid,), col, label in [(j, "followup_ts", "follow-up 24 jam") for j in first] + \
                              [(j, "followup2_ts", "follow-up hari ke-3") for j in second]:
        if _not_a_prospect(jid):
            continue
        with _lock, _db() as c:     # claim it first, so a slow send can never lead to a second one
            if c.execute(f"UPDATE leads SET {col}=? WHERE jid=? AND {col} IS NULL", (now, jid)).rowcount != 1:
                continue
            fallback = FOLLOW_TEXT if _lang(c, jid) == "id" else FOLLOW_TEXT_EN
        task = FOLLOW1_TASK if col == "followup_ts" else FOLLOW2_TASK
        parts = _compose(jid, task)
        if parts is None:                                   # composing failed; an empty answer sends nothing
            parts = [fallback]
        sent = bool(parts) and _deliver(jid, parts, "follow-up")
        with _lock, _db() as c:
            _trail(c, jid, "system", label + (" terkirim" if sent else " GAGAL terkirim, tidak diulang" if parts
                                             else " dilewati: model tidak menulis apa-apa"))
        if sent:
            done.append(jid)
    return done


FOLLOW1_TASK = ("Calon ini belum bales sejak balasan terakhirmu kemarin. Tulis SATU follow-up singkat (1-2 bubble) yang "
                "nyambung sama obrolannya: sebut hal spesifik yang dia cari (tanggal, durasi, kebutuhan) dan kasih satu "
                "alasan ringan buat lanjut atau satu pertanyaan gampang. Jangan ngulang info yang udah dikasih, jangan "
                "maksa, jangan bikin urgensi palsu. Kalau nggak ada detail apa-apa, cukup sapa santai dan tawarin bantuan.")
FOLLOW2_TASK = ("Calon ini udah sempet serius (warm/hot) tapi belum bales lagi sejak follow-up kemarin. Tulis SATU pesan "
                "terakhir yang singkat dan sopan (1-2 bubble): ingetin pilihan yang paling relevan buat dia, kasih jalan "
                "gampang buat lanjut, dan bilang santai kalau rencananya berubah juga gpp. Jangan maksa, jangan ngulang "
                "follow-up kemarin.")
MORNING_TASK = ("Semalam kamu janji ngabarin calon ini pagi ini soal hal yang kamu tanyain ke owner. Sekarang pagi. "
                "Tulis pesan pagi yang singkat (1-3 bubble) ke dia, kamu yang nyapa duluan. {answer}")


def morning_due(now=None):
    """Mornings: 07.30 a digest to the owners of what prospects are waiting on, 08.30 the admin goes back to every
    prospect it promised news "besok pagi" - with the owners' answer if they wrote one (Arahan / a message), else an
    honest update so nobody is left hanging."""
    now = now or time.time()
    lt = _local(now)
    today = f"{lt:%Y-%m-%d}"
    since = lt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - 4 * 3600     # yesterday 20.00
    with _lock, _db() as c:
        if _setting(c, "bot_on", "1") != "1":
            return []
        waiting = c.execute("SELECT jid, name, phone, COALESCE(asked,'[]'), awaiting_ts, booking_ts FROM leads "
                            "WHERE awaiting_ts>=? AND COALESCE(status,'active')='active' ORDER BY awaiting_ts", (since,)).fetchall()
        digest_done = _setting(c, "digest_date") == today
    digest = bool(waiting) and (lt.hour, lt.minute) >= (7, 30) and lt.hour < 11 and not digest_done
    if digest:
        with _lock, _db() as c:     # one statement, so only one caller can claim today's digest
            digest = c.execute("INSERT INTO settings(k, v) VALUES ('digest_date', ?) ON CONFLICT(k) DO UPDATE SET "
                               "v=excluded.v WHERE settings.v IS NOT excluded.v", (today,)).rowcount == 1
    if digest:
        lines = []
        for jid, name, phone, asked, _, booking in waiting:
            qs = json.loads(asked)[-3:]
            lines.append(f"- {name or phone or jid.split('@')[0]}{' (BOOKING SIAP)' if booking else ''}: " + "; ".join(qs))
        text = ("Pagi! Yang nunggu jawaban owner dari semalam:\n" + "\n".join(lines) +
                f"\n\nJam 08.30 {ADMIN_NAME} nyapa mereka duluan. Kalau udah sempet jawab, tulis di Arahan chat-nya biar admin "
                f"yang sampein: {PAGE}")
        for o in OWNERS:
            base.send(o, text, "owner-digest")
    if not ((lt.hour, lt.minute) >= (8, 30) and lt.hour < 11):
        return []
    done = []
    for jid, *_ in waiting:
        if _not_a_prospect(jid):
            continue
        with _lock, _db() as c:
            row = c.execute("SELECT awaiting_ts, COALESCE(instruction,'') FROM leads WHERE jid=? AND awaiting_ts IS NOT NULL "
                            "AND COALESCE(morning_ts,0)<awaiting_ts", (jid,)).fetchone()
            if not row:
                continue
            awaiting, instr = row
            talked = c.execute("SELECT 1 FROM msgs WHERE jid=? AND ts>? AND role IN ('owner','admin','follow-up') AND ts>?",
                               (jid, awaiting, now - 6 * 3600)).fetchone()
            answered = c.execute("SELECT 1 FROM trail WHERE jid=? AND ts>? AND what LIKE 'arahan%'", (jid, awaiting)).fetchone()
            if talked and not answered:          # someone already wrote to them this morning
                c.execute("UPDATE leads SET awaiting_ts=NULL WHERE jid=?", (jid,))
                continue
            if c.execute("UPDATE leads SET morning_ts=?, awaiting_ts=NULL WHERE jid=? AND awaiting_ts=? "
                         "AND COALESCE(morning_ts,0)<awaiting_ts", (now, jid, awaiting)).rowcount != 1:
                continue
        answer = (f"Owner udah jawab lewat arahan ini: \"{instr}\". Sampein jawabannya dengan natural dan lanjutin ke langkah "
                  "berikutnya (misal kirim info transfer dari owner, atau ajak survei)." if answered and instr else
                  "Owner belum ngasih jawaban. Bilang jujur kamu masih nunggu konfirmasi owner dan bakal kabarin begitu ada, "
                  "tanpa nyalahin siapa-siapa; kalau ada yang bisa dia siapin sambil nunggu (tanggal pasti, jumlah orang), "
                  "tanya satu aja.")
        parts = _compose(jid, MORNING_TASK.format(answer=answer))
        sent = bool(parts) and _deliver(jid, parts, "follow-up")
        with _lock, _db() as c:
            _trail(c, jid, "system", "update pagi ke calon " + ("terkirim" if sent else "GAGAL, tidak diulang")
                   + (" (pakai arahan owner)" if answered else ""))
        if sent:
            done.append(jid)
    return done


def _not_a_prospect(jid):
    """Owners testing via /admin and simulated leads never get follow-ups."""
    with _db() as c:
        phone, note = c.execute("SELECT phone, note FROM leads WHERE jid=?", (jid,)).fetchone() or ("", "")
    return is_test(jid, phone, note, OWNERS)


def _compose(jid, task):
    """A message the admin starts itself (follow-ups, morning updates), written by the admin model with the chat so far.
    None when it could not be composed, [] when the model had nothing to say."""
    with _lock, _db() as c:
        chat = c.execute("SELECT ts, role, text FROM msgs WHERE jid=? AND role IN ('prospect','admin','owner','follow-up') "
                         "ORDER BY ts DESC LIMIT 24", (jid,)).fetchall()[::-1]
        earlier = [x for (x,) in c.execute("SELECT text FROM msgs WHERE jid=? AND role IN ('admin','owner','follow-up') "
                                           "ORDER BY ts DESC LIMIT 12", (jid,))]
        instr = (c.execute("SELECT COALESCE(instruction,'') FROM leads WHERE jid=?", (jid,)).fetchone() or [""])[0]
    if not chat:
        return None
    who = {"prospect": "calon", "admin": f"kamu ({ADMIN_NAME})", "owner": "owner (dari nomor ini)", "follow-up": f"kamu ({ADMIN_NAME})"}
    lines = "\n".join(f"[{_local(t):%d/%m %H:%M}] {who.get(r, r)}: {x}" for t, r, x in chat)
    booked = upcoming_bookings()
    peaks = _peaks()
    notes = ("- Tanggal yang SUDAH terisi (di hari check-out sudah bisa check-in): " + ("; ".join(booked) if booked else "belum ada") + "\n"
             + "- Periode PEAK: " + ("; ".join(f"{p['start']}..{p['end']} ({p['name']})" for p in peaks) if peaks else "tidak ada") + "\n")
    prompt = (f"[Catatan internal]\n- Sekarang {HARI[_local().weekday()]} {_local():%d-%m-%Y %H:%M} {TZ}\n- BAHASA BALASAN: {_reply_lang(jid, instr)}\n"
              + (f"- Arahan pemilik khusus chat ini: {instr}\n" if instr else "") + notes +
              f"\nObrolan sejauh ini:\n{lines}\n\nTugas: {task}\nTulis langsung pesannya aja (bubble dipisah baris kosong).")
    try:
        soul = (HOME / "SOUL.md").read_text(encoding="utf-8")
        req = with_voice({"model": ADMIN_MODEL, "max_tokens": 3000,
                          "system": [{"type": "text", "text": soul, "cache_control": {"type": "ephemeral"}}]})
        _voiced.discard(_env("HERMES_SESSION_CHAT_ID"))
        r = _ask(jid, 60, 1, messages=[{"role": "user", "content": prompt}], **req)
        text = "".join(b.text for b in r.content if b.type == "text").strip()
    except Exception as e:
        log.warning("wa-admin: composing a message for %s failed: %r", jid, e)
        return None
    parts = _polish(_paragraphs(text), earlier)
    if not parts:
        log.warning("wa-admin: the model wrote nothing to send to %s", jid)
    return parts


def _deliver(jid, parts, kind):
    """Send bubbles the admin starts itself, a typing pause apart, and log them as one message."""
    ok = base.send(jid, parts[0], kind)
    if not ok:
        return False
    for p in parts[1:]:
        time.sleep(random.uniform(0.4, 1.0))
        base._typing(jid)
        time.sleep(min(max(len(p) / random.uniform(7, 11), 1.2), 6.5))
        base.send(jid, p, kind)
    with _lock, _db() as c:      # not last_out_ts: the next turn must still see it as a message the agent didn't write
        c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, time.time(), "follow-up", "\n\n".join(parts)))
    return True
