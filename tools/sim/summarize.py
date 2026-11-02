import json, sys, glob, statistics
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
R = sys.argv[1] if len(sys.argv) > 1 else "R1"
rows = [json.loads(Path(f).read_text(encoding="utf-8")) for f in sorted(glob.glob(str(Path(__file__).parent / R / "*.json")))]
tot = 0
for r in rows:
    u = r["usage"]; calls = {k: v["calls"] for k, v in u.items()}
    print(f"{r['n']:02d} {r['tag']:<20} turns={r['turns']:<2} stage={r['stage']:<4} status={r['status']:<7} strikes={r['strikes']} Rp{r['idr']:<4} calls={calls} out={[o['kind'] for o in r['outbox']]}")
    tot += r["idr"]
if rows:
    idr = [r["idr"] for r in rows]; per = [r["idr"] / max(r["turns"], 1) for r in rows]
    print(f"\n{len(rows)} chats, total Rp{tot}, avg/chat Rp{statistics.mean(idr):.0f} (min {min(idr)}, max {max(idr)}), avg/turn Rp{statistics.mean(per):.1f}")
    allu = {}
    for r in rows:
        for k, v in r["usage"].items():
            a = allu.setdefault(k, dict(calls=0, inp=0, out=0, cr=0, cw=0, usd=0.0))
            for kk in a: a[kk] += v.get(kk, 0)
            if "usd" not in v: a["usd"] += (v["inp"] * 0.10 + v["out"] * 0.50 + v["cr"] * 0.01 + v["cw"] * 0.125) / 1e6
    for k, v in allu.items():
        usd = v.get("usd", (v["inp"] * 0.10 + v["out"] * 0.50 + v["cr"] * 0.01 + v["cw"] * 0.125) / 1e6)
        print(f"  {k:<9} {v['calls']} calls, in {v['inp']}, out {v['out']}, cache read {v['cr']}, cache write {v['cw']} -> Rp{usd*16500:.0f}")
