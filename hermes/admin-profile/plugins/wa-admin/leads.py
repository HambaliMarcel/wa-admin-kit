"""Print the leads (read-only), from a terminal:

    py -3 leads.py              leads active in the last 7 days, hottest first
    py -3 leads.py --days 30    a longer window
    py -3 leads.py --chat 62812...   one lead's whole chat
"""
import argparse
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

DB = Path(__file__).resolve().parents[2] / "leads.db"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=float, default=7)
    ap.add_argument("--chat")
    a = ap.parse_args()
    if not DB.exists():
        print("Belum ada lead sama sekali.")
        return
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        import yaml
        cfg = yaml.safe_load((DB.parent / "business.yaml").read_text(encoding="utf-8")) or {}
    except (ImportError, OSError):
        cfg = {}
    zone = ZoneInfo(cfg.get("timezone") or "Asia/Jakarta")
    t = lambda x: f"{datetime.fromtimestamp(x, zone):%d/%m %H:%M}" if x else "-"
    if a.chat:
        row = c.execute("SELECT jid FROM leads WHERE phone=? OR jid LIKE ?", (a.chat, f"{a.chat}%")).fetchone()
        if not row:
            print("Lead nggak ketemu."); return
        for ts, role, text in c.execute("SELECT ts, role, text FROM msgs WHERE jid=? ORDER BY ts", row):
            print(f"[{t(ts)}] {role}: {text}")
        return
    since = time.time() - a.days * 86400
    rows = c.execute("SELECT jid, phone, name, stage, first_ts, last_in_ts, last_out_ts, reported, followup_ts, summary, info, "
                     "cost_usd FROM leads WHERE COALESCE(last_in_ts, first_ts)>=? ORDER BY CASE stage WHEN 'hot' THEN 0 "
                     "WHEN 'warm' THEN 1 ELSE 2 END, last_in_ts DESC", (since,)).fetchall()
    counts = {s: sum(1 for r in rows if r[3] == s) for s in ("hot", "warm", "cold")}
    cost = sum(r[11] or 0 for r in rows)
    print(f"{len(rows)} lead dalam {a.days:g} hari: {counts['hot']} hot, {counts['warm']} warm, {counts['cold']} cold "
          f"(biaya AI ~Rp{cost * (cfg.get('idr_per_usd') or 16500):.0f})")
    for jid, phone, name, stage, f0, lin, lout, rep, fup, summ, info, _ in rows:
        info = json.loads(info) if info else {}
        who = name or "(tanpa nama)"
        contact = f"wa.me/{phone}" if phone else jid
        print(f"\n[{stage.upper()}] {who} - {contact}")
        print(f"  chat pertama {t(f0)}, terakhir dari dia {t(lin)}, terakhir dibalas {t(lout)}"
              f"{', rekap terkirim (' + rep + ')' if rep else ''}{', follow-up ' + t(fup) if fup else ''}")
        for k, label in (("duration", "durasi"), ("move_in", "masuk"), ("survey", "survei"), ("price_talk", "harga/nego")):
            if info.get(k):
                print(f"  {label}: {info[k]}")
        if summ:
            print(f"  {summ}")


if __name__ == "__main__":
    main()
