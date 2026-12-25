"""Reading a calendar feed (Airbnb, Booking.com, Google Calendar) and writing our own. Standard library only.

A stay is (start, end) where end is the check-out day: the nights from start up to, not including, end are taken."""
import re
from datetime import date, datetime, timedelta, timezone

LINE = re.compile(r'([A-Za-z0-9-]+)((?:;(?:"[^"]*"|[^;:"])*)*):(.*)')
DURATION = re.compile(r"\+?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?")


def _when(prop, zone, zone_of):
    """A date for an all-day value, else the moment on the business's clock."""
    params, value = prop
    if len(value) == 8:
        return datetime.strptime(value, "%Y%m%d").date()
    moment = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        tz = timezone.utc
    else:
        tz = zone
        if params.get("TZID"):
            try:
                tz = zone_of(params["TZID"])
            except Exception:                  # a name this PC does not know: read it on the business's clock
                pass
    return moment.replace(tzinfo=tz).astimezone(zone)


def _stay(event, zone, zone_of):
    """(start, end) as dates, or None for something that takes no night (a visit from 10 to 12)."""
    start = _when(event["DTSTART"], zone, zone_of)
    all_day = not isinstance(start, datetime)
    if "DTEND" in event:
        end = _when(event["DTEND"], zone, zone_of)
    elif "DURATION" in event:
        w, d, h, m, s = (int(x or 0) for x in DURATION.fullmatch(event["DURATION"][1]).groups())
        end = start + timedelta(weeks=w, days=d, hours=h, minutes=m, seconds=s)
    else:
        end = start + timedelta(days=1) if all_day else start
    if isinstance(end, datetime) == all_day or end < start:
        raise ValueError("start and end do not fit")
    if all_day:
        return start, max(end, start + timedelta(days=1))
    return (start.date(), end.date()) if end.date() > start.date() else None


def parse(data, zone, zone_of):
    """(stays by UID, UIDs of entries that could not be read, number of entries skipped or only partly read).

    `data` is the file's bytes, `zone` the business's time zone, `zone_of` turns a TZID into a time zone.
    Raises ValueError for anything that is not a whole calendar, so that an error page never empties the bookings."""
    text = re.sub(rb"\r?\n[ \t]", b"", data).decode("utf-8", "replace").lstrip("\ufeff")   # folded lines
    lines = text.splitlines()
    if "BEGIN:VCALENDAR" not in lines or "END:VCALENDAR" not in lines:
        raise ValueError("not a whole calendar")
    events, open_parts, event, skipped = [], [], None, 0
    for line in lines:
        m = LINE.fullmatch(line)
        if not m:
            continue
        key, params, value = m.group(1).upper(), m.group(2), m.group(3).strip()
        if key == "BEGIN":
            if value == "VEVENT":
                if event is not None:          # the previous entry never ended
                    skipped += 1
                    del open_parts[open_parts.index("VEVENT"):]
                event = {}
            open_parts.append(value)
        elif key == "END":
            if value == "VEVENT" and event is not None:
                events.append(event)
                event = None
            if value in open_parts:
                del open_parts[open_parts.index(value):]
        elif event is not None and open_parts[-1] == "VEVENT":     # not the alarm inside an entry
            event[key] = ({k.upper(): v.strip('"') for k, v in re.findall(r';([^=;]+)=("[^"]*"|[^;]*)', params)}, value)
    stays, unread = {}, set()
    for event in events:
        uid = event.get("UID", ({}, ""))[1]
        if "RECURRENCE-ID" in event:
            uid += "/" + event["RECURRENCE-ID"][1]
        if event.get("STATUS", ({}, ""))[1].upper() == "CANCELLED":
            continue
        try:
            stay = _stay(event, zone, zone_of)
        except (KeyError, ValueError, AttributeError, OverflowError):
            skipped += 1
            unread.add(uid)
            continue
        if "RRULE" in event:                   # repeats are not expanded: only the first one is kept
            skipped += 1
        if stay:
            key = uid or f"{stay[0]}/{stay[1]}"
            while key in stays:
                key += "+"
            stays[key] = stay
    return stays, unread, skipped


def feed(stays, now):
    """An iCal file of (uid, start, end) stays with 'YYYY-MM-DD' dates and nothing about who."""
    stamp = f"{datetime.fromtimestamp(now, timezone.utc):%Y%m%dT%H%M%SZ}"
    day = lambda d: f"{date.fromisoformat(d):%Y%m%d}"
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//wa-admin-kit//bookings//EN", "CALSCALE:GREGORIAN"]
    for uid, start, end in stays:
        lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{day(start)}",
                  f"DTEND;VALUE=DATE:{day(end)}", "SUMMARY:Terisi", "END:VEVENT"]
    return "\r\n".join(lines + ["END:VCALENDAR", ""])
