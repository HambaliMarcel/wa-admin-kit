"""Taken nights, typed in by an owner, and peak periods."""
from . import holidays
from .base import PEAK, _db, _local, _lock, log


def _peaks():
    """Long weekends and long holidays, from peak.json that holidays.py refreshes monthly (peak_calendar.enabled)."""
    if not PEAK.get("enabled"):
        return []
    try:
        return holidays.upcoming(120, _local().date())
    except Exception as e:
        log.warning("wa-admin: peak calendar unavailable: %r", e)
        return []


def upcoming_bookings(limit=20):
    """Booked stays from today on, as 'dd-mm-yyyy s/d dd-mm-yyyy' (no names: the admin must not leak who)."""
    today = f"{_local():%Y-%m-%d}"
    with _lock, _db() as c:
        rows = c.execute("SELECT start, end FROM bookings WHERE end>=? ORDER BY start LIMIT ?", (today, limit)).fetchall()
    fmt = lambda d: f"{d[8:10]}-{d[5:7]}-{d[0:4]}"
    return [f"{fmt(s)} s/d {fmt(e)}" for s, e in rows]
