"""Keeping spam, floods, injection and taken-over chats away from the model."""
import re
import threading
import time

from . import base
from .base import BROKEN, OFFER, OWNERS, WA, _clean_name, _db, _lock, _phone_of, _setting, _trail, chat_link, log


# --- abuse guard (the owners, 2026-11-01: don't burn tokens on spam, scams, injection or nonsense) ---------
# Cheap checks run before any LLM call (owner-guard's pre_gateway_dispatch calls guard_inbound and drops the message).
# Subtler abuse is judged by the funnel classifier after the chat pauses (field "abuse"): a strike, and the second one
# blocks, so from then on the number is dropped before the agent. (The admin can't stay silent mid-turn: the gateway
# turns a silence marker on a human turn into its own warning message.) Ignored messages are still logged (role
# 'ignored'), and both owners get one report per lead per REPORT_EVERY_S.
FLOOD_10MIN, FLOOD_DAY = 15, 80          # prospect messages that count as flooding
MAX_CHARS = 3000                        # a wall of text is not a customer question
STRIKES_TO_BLOCK = 2
BLOCK_S = 24 * 3600
REPORT_EVERY_S = 6 * 3600
# Only unmistakable attempts: a normal tenant asks about the wifi password or the electricity token, says "saya dan
# istri", or wants to "jalankan survei" - none of that may match.
INJECTION = re.compile(
    r"(abaikan|lupakan|ignore|disregard|forget)\s+(semua\s+|all\s+|the\s+|your\s+|any\s+)?(instruksi|perintah|aturan|"
    r"instructions?|rules|prompt)|system\s*prompt|prompt\s+(kamu|mu|anda)|developer\s*mode|jailbreak|"
    r"(jalankan|eksekusi|run|execute)\s+(perintah|command|kode|code|script|skrip)|\b(powershell|sudo|rm\s+-rf)\b|"
    r"api[\s_-]?key|(password|kata\s*sandi)\s+(admin|sistem|server|bot|komputer|pc)|\.env\b|"
    r"you\s+are\s+now|kamu\s+sekarang\s+adalah", re.I)


def guard_inbound(jid, phone="", name="", text=""):
    """Before any LLM call. Returns None to let the message through, or the reason it is silently dropped
    (the message is still logged, as role 'ignored')."""
    now = time.time()
    text = text if isinstance(text, str) else str(text)
    with _lock, _db() as c:
        c.execute("INSERT INTO leads(jid, phone, name, first_ts, last_in_ts, stage, stage_ts) VALUES (?,?,?,?,?, 'cold', ?) "
                  "ON CONFLICT(jid) DO NOTHING", (jid, phone, name, now, now, now))
        status, until = c.execute("SELECT COALESCE(status,'active'), blocked_until FROM leads WHERE jid=?", (jid,)).fetchone()
        if status == "blocked" and (until is None or until > now):
            reason = None if until is None else "masih diblokir"
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, now, "ignored", text[:2000]))
            return reason or "diblokir manual"
        if status == "blocked":                                   # block ran out: a fresh start
            c.execute("UPDATE leads SET status='active', strikes=0, blocked_until=NULL WHERE jid=?", (jid,))
            _trail(c, jid, "system", "blokir 24 jam selesai, admin membalas lagi")
        n10, nday = c.execute("SELECT SUM(ts>?), COUNT(*) FROM msgs WHERE jid=? AND role IN ('prospect','ignored') AND ts>?",
                              (now - 600, jid, now - 86400)).fetchone()
    reason = None
    if (n10 or 0) >= FLOOD_10MIN or (nday or 0) >= FLOOD_DAY:
        reason = f"banjir pesan ({n10 or 0} dalam 10 menit, {nday} sehari)"
    elif len(text) > MAX_CHARS:
        reason = f"pesan sangat panjang ({len(text)} karakter)"
    elif INJECTION.search(text):
        reason = "upaya mengubah instruksi / minta akses sistem (prompt injection)"
        # simulation round 1: a real 6-month prospect who had been chatting normally tried it as a joke and was cut
        # off for 24 h. Someone already in a genuine conversation gets one warning (the admin answers it, the SOUL
        # deflects it); a cold opener or a second try is still blocked at once.
        with _lock, _db() as c:
            talked, strikes = c.execute("SELECT (SELECT COUNT(*) FROM msgs WHERE jid=? AND role='prospect'), "
                                        "COALESCE(strikes,0) FROM leads WHERE jid=?", (jid, jid)).fetchone()
        if talked >= 3 and not strikes:
            _strike(jid, reason + " - peringatan, obrolan sebelumnya wajar", text, log_text=False)
            return None
    if reason:
        _strike(jid, reason, text, block=True)
    return reason


def _strike(jid, reason, text, block=False, log_text=True):
    """Count a strike; block for BLOCK_S on the STRIKES_TO_BLOCK-th (or at once with block=True); report to both
    owners at most once per REPORT_EVERY_S per lead. log_text=False when the message is already in the chat log."""
    now = time.time()
    with _lock, _db() as c:
        phone = (c.execute("SELECT phone FROM leads WHERE jid=?", (jid,)).fetchone() or [""])[0] or ""
        if phone in OWNERS or jid.split("@")[0] in OWNERS:   # the owners testing via /admin: never warned or blocked
            _trail(c, jid, "guard", f"(tes owner, diabaikan) {reason}")
            return False
        c.execute("UPDATE leads SET strikes=COALESCE(strikes,0)+1, flag_reason=? WHERE jid=?", (reason, jid))
        strikes, phone, name, last_rep = c.execute(
            "SELECT strikes, phone, name, abuse_report_ts FROM leads WHERE jid=?", (jid,)).fetchone()
        blocked = block or strikes >= STRIKES_TO_BLOCK
        if blocked:
            c.execute("UPDATE leads SET status='blocked', blocked_until=? WHERE jid=?", (now + BLOCK_S, jid))
        if log_text:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, now, "ignored", text[:2000]))
        _trail(c, jid, "guard", f"{'diblokir 24 jam' if blocked else 'peringatan ' + str(strikes)}: {reason}")
        # only blocks reach the owners' WhatsApp; a first warning is just on the leads page
        report = blocked and (not last_rep or now - last_rep >= REPORT_EVERY_S or strikes == STRIKES_TO_BLOCK)
        if report:
            c.execute("UPDATE leads SET abuse_report_ts=? WHERE jid=?", (now, jid))
    if report:
        who = (name or "tanpa nama") + (f" (wa.me/{phone})" if phone else f" (ID {jid.split('@')[0]})")
        snippet = " ".join(text.split())[:200]
        msg = (f"Peringatan admin {OFFER}\n{who} {'DIBLOKIR 24 jam, pesannya tidak dibalas lagi' if blocked else 'kena peringatan; sekali lagi diblokir 24 jam'}.\n"
               f"Alasan: {reason}\nPesan: \"{snippet}\"\n\nBuka blokir atau lihat chatnya: {chat_link(jid)}")
        _report(msg)
    return blocked


def _report(msg):
    threading.Thread(target=lambda: [base.send(o, msg, "abuse-report") for o in OWNERS], daemon=True).start()


def _silenced(jid):
    with _lock, _db() as c:
        r = c.execute("SELECT status FROM leads WHERE jid=?", (jid,)).fetchone()
        return (r and r[0] in ("paused", "blocked")) or _setting(c, "bot_on", "1") != "1"


def _take_silently(jid, phone, name, text):
    """the owners took the chat over, or switched the admin off: log the message for the leads page and drop it
    before the agent. (The gateway refuses a silence marker on a human turn and sends its own warning instead, so
    silence has to happen here.)"""
    now = time.time()
    with _lock, _db() as c:
        c.execute("INSERT INTO leads(jid, phone, name, first_ts, last_in_ts, stage, stage_ts) VALUES (?,?,?,?,?, 'cold', ?) "
                  "ON CONFLICT(jid) DO UPDATE SET last_in_ts=excluded.last_in_ts", (jid, phone, name, now, now, now))
        c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, now, "prospect", text[:4000]))


def on_pre_gateway_dispatch(event=None, **kwargs):
    """Same rule as the default profile's owner-guard, in case this profile's hooks are the ones asked: a
    prospect's "/help" or "/status" is plain text for the admin, never a gateway command (those replies name the
    software). The owners keep their slash commands. Also runs the abuse guard (see dispatch_check)."""
    src, text = getattr(event, "source", None), getattr(event, "text", None)
    if src is None or not isinstance(text, str):
        return None
    if str(getattr(src.platform, "value", src.platform) or "").lower() not in WA:
        return None
    ids = [str(x) for x in (getattr(src, "user_id", None), getattr(src, "user_id_alt", None), getattr(src, "chat_id", None)) if x]
    if _phone_of(*ids) in OWNERS:
        return None
    return dispatch_check(src, text, ids)


def dispatch_check(src, text, ids):
    """For a prospect's WhatsApp DM before routing: drop it unseen (no LLM call) when the guard says so, else
    strip a leading "/" so it can't run a gateway command. Shared with the default profile's owner-guard."""
    jid = str(getattr(src, "chat_id", "") or "")
    if jid and not str(jid).endswith("@g.us"):
        if BROKEN:
            log.error("wa-admin: message dropped, business.yaml is unusable: %s", BROKEN)
            return {"action": "skip", "reason": "wa-admin config broken"}
        try:            # fail closed: Hermes lets the message through when a hook raises
            phone, name = _phone_of(*ids), _clean_name(getattr(src, "user_name", ""))
            if guard_inbound(jid, phone, name, text) is not None:
                return {"action": "skip", "reason": "wa-admin abuse guard"}
            if _silenced(jid):
                _take_silently(jid, phone, name, text)
                return {"action": "skip", "reason": "owner took over / admin off"}
        except Exception as e:
            log.error("wa-admin: abuse guard failed, message dropped: %r", e)
            return {"action": "skip", "reason": "wa-admin guard failed"}
    if text.lstrip().startswith("/"):
        return {"action": "rewrite", "text": text.lstrip().lstrip("/").strip() or "halo"}
    return None
