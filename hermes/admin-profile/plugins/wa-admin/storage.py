"""leads.db: the one schema, used by the plugin and the leads page. Standard library only."""
import sqlite3
import time


class _Conn(sqlite3.Connection):
    def __exit__(self, *exc):                  # sqlite3's own `with` commits but leaves the connection open
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


# columns added after the first release, so that an existing database gets them too
ADDED = {
    "leads": (
        ("status", "TEXT DEFAULT 'active'"),     # active | paused (the owner took over) | won | lost | blocked
        ("note", "TEXT"),                        # the owner's private note
        ("instruction", "TEXT"),                 # what the owner told the admin about this lead
        ("stage_lock", "INTEGER DEFAULT 0"),     # the owner set the stage by hand, so the AI keeps it
        ("hidden", "INTEGER DEFAULT 0"),         # archived: kept in the database, not shown on the page
        ("strikes", "INTEGER DEFAULT 0"), ("blocked_until", "REAL"), ("flag_reason", "TEXT"), ("abuse_report_ts", "REAL"),
        ("asked", "TEXT"),                       # questions already passed on to the owners (json list)
        ("judged_ts", "REAL"),                   # prospect messages up to here were already judged for abuse
        ("booking_ts", "REAL"),                  # "booking siap" summary sent to the owners
        ("awaiting_ts", "REAL"),                 # a question/booking went to the owners and the admin promised news
        ("morning_ts", "REAL"),                  # the admin's own morning update to the prospect went out
        ("followup2_ts", "REAL"),                # the day-3 follow-up went out
    ),
    "bookings": (("uid", "TEXT"),),              # the entry's id in a synced calendar; NULL = typed in by an owner
}


def connect(path):
    c = sqlite3.connect(path, timeout=20, factory=_Conn)
    c.execute("PRAGMA journal_mode=WAL")       # the gateway, its threads and the leads page all write
    c.executescript("""
        CREATE TABLE IF NOT EXISTS leads(jid TEXT PRIMARY KEY, phone TEXT, name TEXT, first_ts REAL, last_in_ts REAL,
            last_out_ts REAL, stage TEXT DEFAULT 'cold', stage_ts REAL, reported TEXT DEFAULT '', followup_ts REAL,
            info TEXT, summary TEXT, cost_usd REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS msgs(jid TEXT, ts REAL, role TEXT, text TEXT);
        CREATE INDEX IF NOT EXISTS msgs_jid ON msgs(jid, ts);
        CREATE TABLE IF NOT EXISTS sent(ts REAL, jid TEXT, kind TEXT, ok INTEGER, err TEXT);
        CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS trail(ts REAL, jid TEXT, who TEXT, what TEXT);
        -- taken nights: dates 'YYYY-MM-DD', end = check-out day, which is free for the next guest
        CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, start TEXT, end TEXT, source TEXT, name TEXT,
            note TEXT, jid TEXT, created REAL);
        CREATE TABLE IF NOT EXISTS calendars(name TEXT PRIMARY KEY, last_try REAL, last_ok REAL, error TEXT);
    """)
    for table, columns in ADDED.items():
        have = {r[1] for r in c.execute(f"PRAGMA table_info({table})")}
        for col, ddl in columns:
            if col not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
    return c


def trail(c, jid, who, what):
    c.execute("INSERT INTO trail VALUES (?,?,?,?)", (time.time(), jid, who, what))


def setting(c, k, default=""):
    r = c.execute("SELECT v FROM settings WHERE k=?", (k,)).fetchone()
    return r[0] if r and r[0] is not None else default


def is_test(jid, phone, note, owners):
    """An owner trying the admin (/admin) or a simulated chat (dummy 620... number), not a real prospect."""
    phone, note = phone or "", note or ""
    return (phone in owners or jid.split("@")[0] in owners or "~tes-" in jid or phone.startswith("620")
            or note.startswith(("SIMULASI", "Tes oleh")))
