"""Full-cycle simulation of the WhatsApp admin against prospect personas (a scenarios_*.py file).

The admin side runs the real plugin code (guard, context, voice, polish, classifier) against the profile's real
leads.db, so every chat shows up on the leads page as its own lead (dummy numbers 620<round>000000NN). Nothing
reaches WhatsApp: send/typing/reports are captured instead, and no follow-up is ever due for these leads. The
prospect side is played by Sonnet. Usage of the admin's own model calls is counted per scenario.

  set HERMES_HOME / WA_ADMIN_PROFILE / SIM_SCENARIOS first (see SETUP.md), then
  python run_sim.py R1            # all scenarios, results in R1/
  python run_sim.py R1 3 7        # only scenarios 3 and 7
  python summarize.py R1          # cost and outcome per chat
"""
import json, os, re, sys, time, types, importlib.util
from pathlib import Path
import anthropic
sys.stdout.reconfigure(encoding="utf-8")
H = Path(os.environ.get("HERMES_HOME") or Path.home() / ("AppData/Local/hermes" if os.name == "nt" else ".hermes"))
PROFILE = H / "profiles" / os.environ.get("WA_ADMIN_PROFILE", "admin")
sys.path.insert(0, str(H / "hermes-agent"))
sys.path.insert(0, str(Path(__file__).parent))
from gateway.session_context import set_session_vars, clear_session_vars
SC = importlib.import_module(os.environ.get("SIM_SCENARIOS", "scenarios_rental"))
SCENARIOS = SC.SCENARIOS

KEY = os.environ.get("ANTHROPIC_API_KEY") or next(
    l.split("=", 1)[1].strip() for l in (PROFILE / ".env").read_text(encoding="utf-8").splitlines() if l.startswith("ANTHROPIC_API_KEY="))
os.environ["ANTHROPIC_API_KEY"] = KEY
ROUND = sys.argv[1] if len(sys.argv) > 1 else "R1"
ONLY = {int(x) for x in sys.argv[2:]}
OUT = Path(__file__).parent / ROUND
OUT.mkdir(exist_ok=True)
MAX_TURNS = 16
ADMIN_MODEL = os.environ.get("SIM_MODEL", "claude-sonnet-5-5")
PROSPECT_MODEL = os.environ.get("SIM_PROSPECT_MODEL", "claude-sonnet-5-5")

# --- count every admin-side model call (draft, voice pass, classifier) -------------------------------------
USAGE = []
_orig_create = anthropic.resources.messages.Messages.create


def _counting_create(self, *a, **kw):
    r = _orig_create(self, *a, **kw)
    if _tag[0] != "sim":
        u = r.usage
        USAGE.append(dict(tag=_tag[0], model=str(kw.get("model", "")), inp=u.input_tokens, out=u.output_tokens,
                          cr=getattr(u, "cache_read_input_tokens", 0) or 0, cw=getattr(u, "cache_creation_input_tokens", 0) or 0))
    return r


anthropic.resources.messages.Messages.create = _counting_create
_tag = ["?"]

# --- the real plugin, with every way out to WhatsApp captured ----------------------------------------------
spec = importlib.util.spec_from_file_location("sl", PROFILE / "plugins/wa-admin/__init__.py")
s = importlib.util.module_from_spec(spec); sys.modules["sl"] = s; spec.loader.exec_module(s)
OUTBOX = []
s.base.send = lambda to, text, kind: OUTBOX.append(dict(to=to, kind=kind, text=text)) or 1
s.base._typing = lambda jid: None
s.reply._send_rest = lambda jid, parts: None
s.reply._start_loop = lambda: None; s.reply.HUMAN_DELAY = False
s.guard._report = lambda msg: OUTBOX.append(dict(to="owners", kind="abuse-report", text=msg))
SOUL = (PROFILE / "SOUL.md").read_text(encoding="utf-8")
if os.environ.get("SIM_EFFORT"):
    s.voice.ADMIN_EFFORT = os.environ["SIM_EFFORT"]
client = anthropic.Anthropic(api_key=KEY)

# the seller / customer-service starters name the business with a placeholder: take it from business.yaml
CONTEXT = re.sub(r"\{NAMA_(?:TOKO|BISNIS)\}", lambda m: s.base.BRAND or m.group(0), SC.CONTEXT)
SIM_SYSTEM = "Kamu memerankan " + CONTEXT.replace("{", "{{").replace("}", "}}") + """ Tetap di peran, realistis kayak orang beneran di WhatsApp: singkat, typo wajar,
gaya sesuai persona. Jangan jelasin kalau kamu simulasi. Jangan nulis atas nama admin.

Persona: {persona}
Nama: {name}
Tujuanmu: {goal}

Balas JSON: {{"message": "pesan WA berikutnya (boleh beberapa baris)", "end": true/false}}. end=true kalau obrolan
sewajarnya selesai (deal, nyerah, pergi, atau udah nggak ada yang perlu ditanya) - pesan terakhir tetap diisi (boleh
"ok"/"makasih"). Jangan end sebelum pesan ke-8 kecuali admin berhenti membalas; biasanya 8-14 pesan.
Sekarang tengah malam WIB (sekitar jam 01.00), jadi sapaan "selamat siang" nggak cocok."""
SIM_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["message", "end"],
              "properties": {"message": {"type": "string"}, "end": {"type": "boolean"}}}


def prospect_turn(sc, convo):
    msgs = [{"role": "assistant" if who == "calon" else "user", "content": text} for who, text in convo]
    if not msgs or msgs[0]["role"] == "assistant":
        msgs.insert(0, {"role": "user", "content": "(mulai chat duluan ke admin)"})
    _tag[0] = "sim"
    r = client.messages.create(model=PROSPECT_MODEL, max_tokens=1500, output_config={"effort": "low", "format": {"type": "json_schema", "schema": SIM_SCHEMA}},
                               system=SIM_SYSTEM.format(**sc), messages=msgs)
    return json.loads("".join(b.text for b in r.content if b.type == "text"))


def admin_turn(jid, text, history):
    """What the gateway does for one inbound message, with the plugin's hooks in the same order."""
    src = types.SimpleNamespace(platform=types.SimpleNamespace(value="whatsapp"), user_id=jid, user_id_alt=None,
                                chat_id=jid, chat_type="dm", user_name="")
    d = s.dispatch_check(src, text, [jid])
    if d and d.get("action") == "skip":
        return None, d.get("reason", "skip")
    if d and d.get("action") == "rewrite":
        text = d["text"]
    ctx = (s.on_pre_llm_call(user_message=text, platform="whatsapp", sender_id=jid) or {}).get("context", "")
    msgs = history + [{"role": "user", "content": (ctx + "\n\n" + text) if ctx else text}]
    _tag[0] = "admin"
    req = s.with_voice({"model": ADMIN_MODEL, "max_tokens": 4000,
                        "system": [{"type": "text", "text": SOUL, "cache_control": {"type": "ephemeral"}}]})
    r = client.messages.create(messages=msgs, **req)
    draft = "".join(b.text for b in r.content if b.type == "text").strip() or "oke kak"
    _tag[0] = "style"
    s.on_transform_llm_output(response_text=draft)
    for t in list(s.base._timers.values()):
        t.cancel()
    s.base._timers.clear()
    with s.base._db() as c:
        sent = c.execute("SELECT text FROM msgs WHERE jid=? AND role='admin' ORDER BY ts DESC LIMIT 1", (jid,)).fetchone()[0]
    history.append({"role": "user", "content": text})
    history.append({"role": "assistant", "content": draft})
    return sent, None


def classify(jid):
    _tag[0] = "classify"
    try:
        s.funnel.classify(jid)
    except Exception as e:
        print("   classify failed:", e)


def run(sc):
    n = sc["n"]
    jid = f"620{ROUND[-1]}000000{n:02d}@s.whatsapp.net"
    with s.base._db() as c:                              # a re-run of the same round starts clean
        for t in ("msgs", "trail"):
            c.execute(f"DELETE FROM {t} WHERE jid=?", (jid,))
        c.execute("DELETE FROM leads WHERE jid=?", (jid,))
    tok = set_session_vars(platform="whatsapp", chat_id=jid, user_id=jid, chat_type="dm", user_name=sc["name"])
    del USAGE[:]; del OUTBOX[:]
    convo, history, log = [], [], []
    try:
        for turn in range(MAX_TURNS):
            p = prospect_turn(sc, convo)
            convo.append(("calon", p["message"]))
            reply, skipped = admin_turn(jid, p["message"], history)
            log.append(dict(calon=p["message"], admin=reply, skipped=skipped))
            print(f"[{n:02d} {sc['tag']}] > {p['message'][:110]!r}")
            print(f"            < {(reply or '(DIAM: ' + str(skipped) + ')')[:160]!r}")
            convo.append(("admin", reply or "(admin tidak membalas)"))
            if turn in (5, 10):
                classify(jid)
            if p["end"]:
                break
        classify(jid)
    finally:
        clear_session_vars(tok)
    with s.base._db() as c:
        c.execute("UPDATE leads SET name=?, note=?, followup_ts=?, followup2_ts=followup_ts WHERE jid=?",
                  (f"SIM{ROUND}-{n:02d} {sc['tag']} ({sc['name']})", f"SIMULASI {ROUND}: {sc['persona'][:160]}", time.time(), jid))
        lead = c.execute("SELECT stage, status, strikes, info FROM leads WHERE jid=?", (jid,)).fetchone()
    by, usd = {}, 0.0
    for u in USAGE:
        b = by.setdefault(u["tag"], dict(calls=0, inp=0, out=0, cr=0, cw=0, usd=0.0))
        b["calls"] += 1
        for k in ("inp", "out", "cr", "cw"):
            b[k] += u[k]
        cost = s.models.usd(u["model"], u["inp"], u["out"], u["cr"], u["cw"])
        b["usd"] += cost
        usd += cost
    res = dict(n=n, tag=sc["tag"], jid=jid, turns=len(log), stage=lead[0], status=lead[1], strikes=lead[2],
               info=json.loads(lead[3] or "{}"), usage=by, usd=usd, rate=s.base.IDR_PER_USD, idr=round(usd * s.base.IDR_PER_USD), outbox=list(OUTBOX), log=log)
    (OUT / f"{n:02d}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[{n:02d}] done: {len(log)} turns, stage {lead[0]}, status {lead[1]}, ~Rp{res['idr']}\n")
    return res


if __name__ == "__main__":
    todo = [sc for sc in SCENARIOS if not ONLY or sc["n"] in ONLY]
    for sc in todo:            # sequential: the plugin keeps per-process state (timers, usage tag)
        try:
            run(sc)
        except Exception as e:
            print(f"[{sc['n']:02d}] FAILED: {e!r}")
