"""Taken nights (typed in by an owner, or read from the calendars in business.yaml) and peak periods."""
import http.client
import ipaddress
import socket
import time
from datetime import timedelta
from urllib.parse import urljoin, urlsplit

from . import bizconfig, holidays, ical
from .base import CFG, PEAK, ZONE, _db, _local, _lock, _trail, log

CALENDARS = CFG.get("calendars") or []
MAX_BYTES = 2_000_000
TIMEOUT_S, TOTAL_S = 20, 60
KEEP_PAST_DAYS = 62                      # older entries are not imported (Google Calendar keeps years of them)


def _peaks():
    """Long weekends and long holidays, from peak.json that holidays.py refreshes monthly (peak_calendar.enabled)."""
    if not PEAK.get("enabled"):
        return []
    try:
        return holidays.upcoming(120, _local().date())
    except Exception as e:
        log.warning("wa-admin: peak calendar unavailable: %r", e)
        return []


def upcoming_bookings():
    """The taken stays from today on, merged where they touch, without names: the admin must not leak who."""
    with _lock, _db() as c:
        rows = c.execute("SELECT start, end FROM bookings WHERE end>? ORDER BY start", (f"{_local():%Y-%m-%d}",)).fetchall()
    merged = []
    for start, end in rows:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    fmt = lambda d: f"{d[8:10]}-{d[5:7]}-{d[0:4]}"
    return [f"check-in {fmt(s)} check-out {fmt(e)}" for s, e in merged]


# --- calendar sync ---------------------------------------------------------------------------------------
class CalendarError(Exception):
    """The reason, in the words the leads page shows. Never holds the address, which carries a secret."""


class _PublicHTTPS(http.client.HTTPSConnection):
    """Connects only to public addresses, and to the very address that was checked."""

    def connect(self):
        found = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not all(ipaddress.ip_address(a[4][0]).is_global for a in found):
            raise CalendarError("alamatnya menunjuk ke jaringan lokal")
        for i, address in enumerate(found, 1):       # an IPv6 address may come first on a PC without IPv6
            try:
                sock = socket.create_connection(address[4][:2], self.timeout)
                break
            except OSError:
                if i == len(found):
                    raise
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def fetch(url):
    """The calendar file behind an https address, within a size and time limit."""
    deadline = time.monotonic() + TOTAL_S
    for _ in range(5):
        u = urlsplit(url)
        if u.scheme != "https" or not u.hostname:
            raise CalendarError("alamat harus https://")
        conn = _PublicHTTPS(u.hostname, u.port or 443, timeout=TIMEOUT_S)
        try:
            conn.request("GET", (u.path or "/") + (f"?{u.query}" if u.query else ""), headers={"User-Agent": "wa-admin-kit"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308):
                url = urljoin(url, r.getheader("Location") or "")
                continue
            if r.status != 200:
                raise CalendarError(f"server kalender menjawab {r.status}")
            data = bytearray()
            while chunk := r.read1(65536):
                data += chunk
                if len(data) > MAX_BYTES:
                    raise CalendarError("file kalender terlalu besar")
                if time.monotonic() > deadline:
                    raise CalendarError("terlalu lama")
            if r.length:                                  # the connection ended before the announced size
                raise CalendarError("file kalender terpotong")
            return bytes(data)
        finally:
            conn.close()
    raise CalendarError("terlalu banyak redirect")


def sync_calendars():
    """Read every calendar into the bookings table. One that can't be read keeps what it had; an owner's own
    bookings are never touched."""
    for cal in CALENDARS:
        _sync_one(cal["name"], cal["url"])
    names = [cal["name"] for cal in CALENDARS]
    marks = ",".join("?" * len(names))
    with _lock, _db() as c:                  # a calendar taken out of business.yaml takes its bookings with it
        c.execute(f"DELETE FROM bookings WHERE uid IS NOT NULL AND source NOT IN ({marks})", names)
        c.execute(f"DELETE FROM calendars WHERE name NOT IN ({marks})", names)


def _sync_one(name, url):
    try:
        stays, unread, skipped = ical.parse(fetch(url), ZONE, bizconfig.zone)
        error = ""
    except CalendarError as e:
        error = str(e)
    except ValueError:
        error = "isinya bukan kalender yang utuh"
    except Exception as e:
        error = f"tidak bisa dibuka ({type(e).__name__})"
    now = time.time()
    with _lock, _db() as c:
        c.execute("INSERT INTO calendars(name, last_try, error) VALUES (?,?,?) ON CONFLICT(name) DO UPDATE SET "
                  "last_try=excluded.last_try, error=excluded.error", (name, now, error))
        if error:
            log.warning("wa-admin: calendar %s not read: %s", name, error)
            return
        _store(c, name, stays, unread)
        c.execute("UPDATE calendars SET last_ok=?, error=? WHERE name=?",
                  (now, f"{skipped} entri rusak atau berulang tidak terbaca penuh, cek kalendernya" if skipped else "", name))


def _store(c, name, stays, unread):
    """Make the calendar's rows match the feed: new, moved and cancelled entries, matched by their UID."""
    today = _local().date()
    oldest = (today - timedelta(KEEP_PAST_DAYS)).isoformat()
    have = {uid: (i, s, e) for i, uid, s, e in
            c.execute("SELECT id, uid, start, end FROM bookings WHERE source=? AND uid IS NOT NULL", (name,))}
    new = moved = gone = 0
    for uid, (start, end) in stays.items():
        start, end = start.isoformat(), end.isoformat()
        if uid not in have:
            if end >= oldest:
                c.execute("INSERT INTO bookings(start, end, source, name, note, created, uid) VALUES (?,?,?,'','',?,?)",
                          (start, end, name, time.time(), uid))
                new += 1
        elif have[uid][1:] != (start, end):
            c.execute("UPDATE bookings SET start=?, end=? WHERE id=?", (start, end, have[uid][0]))
            moved += 1
    for uid, (i, _, end) in have.items():
        # feeds drop past stays, so only one that has not ended yet counts as cancelled
        if uid not in stays and uid not in unread and end > today.isoformat():
            c.execute("DELETE FROM bookings WHERE id=?", (i,))
            gone += 1
    if new or moved or gone:
        _trail(c, "", "kalender", f"{name}: {new} baru, {moved} pindah, {gone} dibatalkan")
