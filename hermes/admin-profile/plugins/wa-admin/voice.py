"""How a reply sounds: the admin's own voice, the reply language, the rewrite pass and the last touches."""
import json
import re

from .base import ADMIN_NAME, HARI, HOME, TZ, _db, _env, _local, log
from .models import ADMIN_EFFORT, MODEL, _ask, _no_thinking

BUBBLES = 3                              # at most this many WhatsApp bubbles per reply


_voiced = set()


def with_voice(req):
    model = str(req.get("model", ""))
    if not model or "haiku" in model:
        return req
    try:
        voice = (HOME / "VOICE.md").read_text(encoding="utf-8")
    except OSError:
        return req
    system = req.get("system")
    if isinstance(system, str):
        if voice.strip()[:40] not in system:
            req = {**req, "system": system + "\n" + voice}
    elif isinstance(system, list) and system:
        blocks = [dict(b) for b in system]
        last = next((b for b in reversed(blocks) if b.get("type") == "text"), None)
        if last is not None and voice.strip()[:40] not in last.get("text", ""):
            last["text"] = last["text"] + "\n" + voice         # keeps that block's cache_control
            req = {**req, "system": blocks}
    # medium effort whatever the gateway's reasoning setting is (Sonnet 5.5 defaults to high, which costs more
    # thinking than a chat reply needs); Sonnet 5.5 rejects sampling parameters and a "disabled" thinking block
    req = {k: v for k, v in req.items() if k not in ("temperature", "top_p", "top_k")}
    req["thinking"] = {"type": "adaptive"}
    req["output_config"] = {**(req.get("output_config") or {}), "effort": ADMIN_EFFORT}
    _voiced.add(_env("HERMES_SESSION_CHAT_ID"))
    return req


# Simulation round 1 (2026-11-02): a Singaporean, an Australian and a Shanghai tourist all got replies half in
# Indonesian, because the drafts and the voice guide lean Indonesian. The language is decided here instead, from what
# the prospect actually writes (or the owners' instruction for the chat), and both passes are told.
ID_WORDS = set("yang dan di ke dari ini itu ada nggak gak ga tidak bisa mau kak min aku saya kamu udah sudah belum "
               "berapa brp gimana gmn apa kalo kalau dong ya sih deh nih juga jg buat untuk sama sm tapi tp boleh "
               "unit sewa harga malam bulan minggu tanggal tgl nginap nginep masih msh".split())
EN_WORDS = set("the and is are you your i i'm im my me what how much can could would will do does to for of in on "
               "with have has it this that there please thanks thank ok okay yes no available price night week month "
               "lah ah leh lor got or not".split())


def _lang_of(text):
    if re.search(r"[一-鿿]", text):
        return "Mandarin (中文)"
    words = re.findall(r"[a-z']+", text.lower())
    i, e = sum(w in ID_WORDS for w in words), sum(w in EN_WORDS for w in words)
    if e >= 2 and e > i * 1.5:
        return "English"
    if i >= 1 and i >= e:
        return "Indonesia"
    return None                                     # too short to tell ("ok", "y", "hm")


def _reply_lang(jid, instr=""):
    if re.search(r"english|inggris|singlish", instr or "", re.I):
        return "English"
    if re.search(r"mandarin|chinese|china|中文", instr or "", re.I):
        return "Mandarin (中文)"
    with _db() as c:
        said = [x for (x,) in c.execute("SELECT text FROM msgs WHERE jid=? AND role='prospect' ORDER BY ts DESC LIMIT 4", (jid,))]
    for x in said:
        lang = _lang_of(x)
        if lang:
            return lang
    return "Indonesia"


# --- the voice pass ---------------------------------------------------------------------------------------
# Owner feedback, 2026-11-02: one prompt carrying both the facts and every style rule kept losing some of them
# (stiff phrasing, the same closing line twice, "silakan"). So the main turn drafts the content from SOUL.md and a
# second, small call rewrites it in the chat voice of STYLE.md, seeing the recent chat so it does not repeat itself.
# Numbers that matter (prices, times, wa.me links) must survive the rewrite, else the draft is sent as it was.
STYLE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["bubbles"],
                "properties": {"bubbles": {"type": "array", "items": {"type": "string"}}}}
WHO = {"prospect": "calon", "admin": ADMIN_NAME.lower(), "owner": "owner", "follow-up": ADMIN_NAME.lower()}


def _style(jid, draft, chat, earlier, name="", lang="Indonesia"):
    try:
        guide = (HOME / "STYLE.md").read_text(encoding="utf-8")
    except OSError:
        return None
    lines = "\n".join(f"{WHO.get(r, r)}: {' '.join(str(x).split())[:400]}" for r, x in chat)
    prompt = (f"Sekarang {HARI[_local().weekday()]} {_local():%d-%m-%Y %H:%M} {TZ}\n"
              + f"BAHASA BALASAN: {lang}\n"
              + (f"Nama calon: {name}\n" if name and not name.isdigit() else "")
              + f"\nObrolan terakhir (lama ke baru):\n{lines or '(belum ada)'}\n"
              + f"\nBalasan {ADMIN_NAME} sebelumnya (jangan ulang kalimat/pembuka/emoji-nya):\n"
              + ("\n".join("- " + " ".join(x.split())[:200] for x in earlier[:6]) or "(belum ada)")
              + f"\n\nDRAFT jawaban {ADMIN_NAME} buat pesan terakhir calon:\n<<<\n{draft}\n>>>")
    try:
        resp = _ask(
            jid, 25, 1, model=MODEL, max_tokens=900, **_no_thinking(MODEL),
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": STYLE_SCHEMA}},
            system=[{"type": "text", "text": guide, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": prompt}])
        if resp.stop_reason == "refusal":
            return None
        bubbles = [b.strip() for b in json.loads("".join(x.text for x in resp.content if x.type == "text"))["bubbles"]
                   if b and b.strip()]
    except Exception as e:
        log.warning("wa-admin: style pass failed, sending the draft: %r", e)
        return None
    if not bubbles:
        return None
    # dropping an unasked detail is the point of the pass; a price, time or number that changed or appeared is not
    invented = _key_numbers(" ".join(bubbles)) - _key_numbers(draft)
    if invented:
        log.warning("wa-admin: style pass changed numbers %s, sending the draft", sorted(invented))
        return None
    return [b.replace("\n\n", "\n") for b in bubbles]


def _key_numbers(text):
    """Prices, clock times and wa.me numbers, reduced to their significant digits so "Rp250.000" == "250rb" and
    "Rp7.000.000" == "7jt"."""
    found = set(re.findall(r"wa\.me/(\d+)", text))
    money = r"(?:rp\.?\s*)(\d[\d.,]*)|(\d[\d.,]*)\s*(?:rb|ribu|k\b|jt|juta|mio)"
    for a, b in re.findall(money, text, re.I):
        digits = re.sub(r"\D", "", a or b).lstrip("0").rstrip("0")
        if digits:
            found.add(digits)
    for h, m in re.findall(r"\b(\d{1,2})[.:](\d{2})\b(?!\s*(?:rb|ribu|jt|juta|\d))", text):
        found.add(f"{int(h)}:{m}")
    return found


def _paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]


# Simulation round 5: with no tools to call, Sonnet once answered "hm" with a stray tool-call block and
# "Maaf, abaikan itu. Ini balasan saya:" - straight to the prospect, and the classifier then read it as injection.
ARTIFACT = re.compile(r"</?\s*(?:invoke|parameter|function_calls|antml)[^>]*>|```|\babaikan itu\b|\bini balasan saya\b|"
                      r"\b(?:ignore|disregard) (?:that|the above)\b", re.I)


def _strip_artifacts(parts):
    return [p for p in parts if not ARTIFACT.search(p)]


def _polish(parts, earlier):
    """Deterministic last touches the model keeps forgetting: emoji frequency, no full stop closing a bubble."""
    parts = _strip_artifacts(_paragraphs("\n\n".join(parts)))
    parts = _paragraphs(_tame_emoji("\n\n".join(parts), earlier))
    laughed = any(LAUGH.search(x) for x in earlier[:2])
    out = []
    for p in parts:
        p = re.sub(r"\bsilakan\b", "boleh", p, flags=re.I)
        if laughed:                                              # no "hehe" three replies running
            p = re.sub(r"[ \t]{2,}", " ", LAUGH.sub("", p)).strip(" ,")
        p = re.sub(r"(?<!\.)\.\s*$", "", p.rstrip())              # "..." keeps its dots; "jam 13.00." loses the last
        if p:
            out.append(p)
    if len(out) > BUBBLES:
        out = out[:BUBBLES - 1] + ["\n".join(out[BUBBLES - 1:])]
    return out


LAUGH = re.compile(r"[ \t]*\b(?:he){2,}\b|[ \t]*\bwk(?:wk)+\b", re.I)


# Owner feedback, 2026-11-02: emoji not too often and not the same one again. The model kept ending two replies in a row
# with the same 🙏 despite the SOUL, so it is enforced here: none if either of the last two replies had one, and an
# emoji already used in this chat is swapped for an unused one of the same mood.
EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]️?")
EMOJI_KIN = [["🙏", "🙂", "😊"], ["😁", "🤣", "😆", "😄"], ["😅", "🥲", "🙏"], ["👍", "👌"]]


def _tame_emoji(text, earlier):
    if not EMOJI.search(text):
        return text
    if any(EMOJI.search(x) for x in earlier[:2]):
        drop = lambda m: "\x00"
    else:
        used = {e for x in earlier for e in EMOJI.findall(x)}
        first = []

        def drop(m):
            e = m.group(0)
            if first:                                  # one emoji per reply
                return "\x00"
            if e in used:
                kin = next((k for k in EMOJI_KIN if e in k), [])
                e = next((k for k in kin if k not in used), "\x00")
            first.append(e)
            return e
    out = EMOJI.sub(drop, text)
    # a dropped emoji mid-sentence still needs its pause: a new sentence after it gets a full stop, the rest a comma
    out = re.sub(r"[ \t]*\x00[ \t]*(?=[A-Z])", ". ", out)
    out = re.sub(r"[ \t]*\x00[ \t]*(?=\w)", ", ", out).replace("\x00", "")
    return "\n".join(re.sub(r"[ \t]{2,}", " ", line).rstrip() for line in out.split("\n")).strip()
