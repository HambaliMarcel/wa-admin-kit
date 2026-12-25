"""Peak-season calendar (peak_calendar in business.yaml): every long weekend and long holiday in Indonesia
can carry a peak price. Recomputed monthly (a scheduled task, see SETUP.md) from Google's public
Indonesian holiday calendar, which carries the national holidays and the government's cuti bersama.

A peak period is any run of 3+ days off in a row, where days off are weekends, national holidays and cuti bersama,
and a single working day squeezed between two days off (harpitnas) counts as off too. Christmas to New Year is always
peak. The nights that cost the peak rate are the eve of the run and every night inside it except the last day.

  python holidays.py          # refresh peak.json next to this file and print the periods
"""
import json
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ICS = "https://calendar.google.com/calendar/ical/id.indonesian%23holiday%40group.v.calendar.google.com/public/basic.ics"
OUT = Path(__file__).with_name("peak.json")


def today():
    """Today's date in the business's time zone (`timezone` in business.yaml)."""
    try:
        import yaml
        cfg = yaml.safe_load((Path(__file__).resolve().parents[2] / "business.yaml").read_text(encoding="utf-8")) or {}
    except (ImportError, OSError):
        cfg = {}
    return datetime.now(ZoneInfo(cfg.get("timezone") or "Asia/Jakarta")).date()


def fetch_holidays():
    raw = urllib.request.urlopen(urllib.request.Request(ICS, headers={"User-Agent": "wa-admin-kit"}), timeout=30).read()
    days = {}
    for ev in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", raw.decode("utf-8", "replace"), re.S):
        d = re.search(r"DTSTART;VALUE=DATE:(\d{8})", ev)
        name = re.search(r"SUMMARY:(.*)", ev)
        desc = re.search(r"DESCRIPTION:(.*)", ev)
        if not d or not desc or "libur nasional" not in desc.group(1).lower():
            continue                                  # "Perayaan" entries (1 Ramadan, Malam Tahun Baru) are not days off
        day = date(int(d.group(1)[:4]), int(d.group(1)[4:6]), int(d.group(1)[6:]))
        days[day] = (name.group(1).strip() if name else "libur").replace(" (belum pasti)", "")
    return days


def peak_periods(holidays, start, end):
    off = {start + timedelta(i) for i in range((end - start).days + 1)
           if (start + timedelta(i)).weekday() >= 5 or (start + timedelta(i)) in holidays}
    for d in list(off):                               # harpitnas: one working day between two days off
        if d + timedelta(1) not in off and d + timedelta(2) in off:
            off.add(d + timedelta(1))
    for y in range(start.year - 1, end.year + 1):     # Natal - tahun baru is always peak
        off |= {date(y, 12, 24) + timedelta(i) for i in range(10)}
    periods, run = [], []
    for d in sorted(off):
        if run and d != run[-1] + timedelta(1):
            periods.append(run); run = []
        run.append(d)
    if run:
        periods.append(run)
    out = []
    for run in periods:
        if run[-1] < start:                          # last year's Christmas block, already over
            continue
        names = sorted({holidays[d] for d in run if d in holidays})
        if len(run) < 3 or not names and not any(d.month == 12 and d.day >= 24 or d.month == 1 and d.day <= 2 for d in run):
            continue                                  # an ordinary weekend is not peak
        nights = [run[0] - timedelta(1)] + run[:-1]
        out.append({"start": run[0].isoformat(), "end": run[-1].isoformat(), "nights": [n.isoformat() for n in nights],
                    "name": ", ".join(names) or "Natal & Tahun Baru"})
    return out


def refresh():
    now = today()
    periods = peak_periods(fetch_holidays(), now, now + timedelta(400))
    OUT.write_text(json.dumps({"updated": now.isoformat(), "source": "Google Calendar - Hari libur di Indonesia",
                               "periods": periods}, ensure_ascii=False, indent=1), encoding="utf-8")
    return periods


def upcoming(days=120, start=None):
    """Peak periods starting within `days`, for the admin's context. Empty if the file is missing or stale-proof."""
    try:
        data = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    start = start or today()
    horizon = start + timedelta(days)
    return [p for p in data.get("periods", []) if date.fromisoformat(p["end"]) >= start and date.fromisoformat(p["start"]) <= horizon]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for p in refresh():
        print(f"{p['start']} .. {p['end']}  ({len(p['nights'])} malam peak)  {p['name']}")
