"""Try the leads page with made-up chats. No WhatsApp, no Hermes, no API key.

    python tools/demo.py                # then open http://127.0.0.1:8751
    python tools/demo.py --port 9000

The chats live in a temporary folder that is deleted when you stop it (Ctrl+C). Messages you send go to a stand-in for
the WhatsApp bridge inside this program, which answers as the prospect. Nobody receives anything.
"""
import argparse
import json
import os
import random
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml

sys.dont_write_bytecode = True
REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "web"), str(REPO / "hermes" / "admin-profile" / "plugins" / "wa-admin")]
import storage                                               # noqa: E402

HOUR, DAY = 60, 24 * 60                                      # minutes, the unit of every "ago" below
MONTHS = "Jan Feb Mar Apr Mei Jun Jul Agu Sep Okt Nov Des".split()


def chats(day):
    """The hand-written ones: (name, stage, status, what the classifier noted, [(minutes ago, role, text)], extras).
    `day(n)` is the date n days from now, as people write it."""
    p, a, o, f = "prospect", "admin", "owner", "follow-up"
    return [
        ("Raka Pratama", "hot", "active", dict(
            summary="Kerja di proyek dekat apartemen, mau ambil seminggu buat berdua. Udah setuju harga, tinggal bayar.",
            needs="tempat tinggal dekat proyek", duration="7 malam", move_in=day(6), people="2 orang", price_talk="setuju Rp2,5 jt",
            next_step="Kirim info transfer", source="Mamikos", bk_dates=f"{day(6)} sampai {day(13)}", bk_people="2 orang",
            bk_price="Rp2,5 jt (1 minggu)"),
         [(52, p, "Halo, 1BR nya masih ada?"),
          (51, a, "Halo Kak Raka, masih ada.\n\nMau buat tanggal berapa dan berapa lama?"),
          (47, p, f"tgl {day(6)} semingguan, berdua sama istri"),
          (46, a, f"Bisa, {day(6)} sampai {day(13)} masih kosong.\n\nSeminggu Rp2,5 jt, udah termasuk listrik sama wifi."),
          (39, p, "parkir mobil ada?"),
          (38, a, "Ada kak, di basement. Rp5 rb per jam, atau langganan mingguan ke pengelola."),
          (6, p, "ok deal ya, transfer ke mana?"),
          (5, a, "Siap kak, aku mintain nomor rekeningnya ke owner dulu ya. Sebentar lagi aku kabarin."),
          (3, p, "oke ditunggu, soalnya mau pesen tiket kereta sekalian")],
         dict(cost=.061, deal=5, trail=[(45, "AI", "naik ke WARM: Pastikan tanggal"), (44, "system", "rekap WARM dikirim ke pemilik"),
                                        (4, "AI", f"BOOKING SIAP: {day(6)} sampai {day(13)} · Rp2,5 jt"),
                                        (4, "system", "rekap HOT dikirim ke pemilik")])),
        ("Nadia Putri", "warm", "active", dict(
            summary="Mahasiswa S2, cari sewa tiga bulan mulai bulan depan. Mau lihat unitnya dulu.",
            needs="dekat kampus, tenang", duration="3 bulan", move_in="awal bulan depan", people="1 orang",
            survey=f"{day(2)} jam 10", next_step="Konfirmasi survei", source="Instagram"),
         [(200, p, "Siang kak, kalau sewa 3 bulan berapa?"),
          (199, a, "Siang Kak Nadia. Tiga bulan Rp5,8 jt per bulan, listrik dan wifi udah masuk."),
          (190, p, "boleh lihat dulu gak?"),
          (189, a, f"Boleh banget. {day(2)} jam 10 gimana?"),
          (96, p, "boleh kak, aku dari kampus jalan kaki"),
          (95, a, "Oke, aku catat dulu ya. Nanti aku kabarin lagi sebelum jamnya.")],
         dict(cost=.038, instruction=f"Survei {day(2)} jam 10 oke, ketemu di lobi tower A",
              trail=[(94, "AI", "naik ke WARM: Konfirmasi survei"), (93, "system", "rekap WARM dikirim ke pemilik"),
                     (60, "Pemilik", f"arahan untuk chat ini: Survei {day(2)} jam 10 oke, ketemu di lobi tower A")])),
        ("Dimas", "hot", "paused", dict(
            summary="Mau enam bulan, nego jadi Rp5,4 jt per bulan. Pemilik yang lanjutin.", duration="6 bulan", people="2 orang",
            price_talk="minta Rp5,4 jt per bulan", next_step="Putusin harga", source="teman"),
         [(DAY + 300, p, "kalo 6 bulan bisa kurang ga bang"),
          (DAY + 299, a, "Harga bulanannya Rp5,8 jt, Kak. Buat enam bulan aku tanyain ke owner dulu ya."),
          (DAY + 40, o, "Halo Mas Dimas, saya pemiliknya. Rp5,5 jt per bulan kalau bayar tiga bulan di depan, gimana?"),
          (DAY + 12, p, "wah 5,4 deh pak, saya bayar 3 bulan langsung"),
          (170, o, "Boleh, saya siapkan kontraknya ya."),
          (24, p, "siap pak. ktp nya difoto aja atau dibawa?")],
         dict(cost=.044, note="Orangnya enak diajak ngobrol. Kontrak pakai format yang lama.",
              trail=[(DAY + 298, "AI", "naik ke HOT: Putusin harga"), (DAY + 297, "system", "rekap HOT dikirim ke pemilik"),
                     (DAY + 41, "Pemilik", "diambil alih pemilik (admin diam)")])),
        ("Emma", "warm", "active", dict(
            summary="Speaks English, coming for a short course. Asked about a monthly stay and the pool.", lang="en",
            duration="1 bulan", move_in=day(20), people="1 orang", next_step="Tunggu kabar tanggal pasti"),
         [(9 * HOUR, p, "Hi! Is the apartment free next month? I'm coming for a course"),
          (9 * HOUR - 1, a, f"Hi Emma, yes it is, from {day(20)}.\n\nA month is Rp5.8 million, with electricity and wifi included."),
          (9 * HOUR - 8, p, "Great. Is there a pool?"),
          (9 * HOUR - 9, a, "There is, on the 3rd floor, open from 6 am to 9 pm.\n\nDo you already know which day you'll arrive?")],
         dict(cost=.033)),
        ("Sari Wulandari", "hot", "won", dict(
            summary=f"Nginep {day(-3)} sampai {day(1)} sama keluarga. Udah bayar lunas.", duration="4 malam", people="4 orang",
            price_talk="Rp1,52 jt", next_step="Kunci diambil di lobi", bk_dates=f"{day(-3)} sampai {day(1)}", bk_people="4 orang",
            bk_price="Rp1,52 jt (4 malam x Rp380 rb)"),
         [(8 * DAY, p, f"buat {day(-3)} 4 malam bisa? sekeluarga"),
          (8 * DAY - 1, a, "Bisa kak. Empat malam Rp1,52 jt, muat berempat, ada satu kasur tambahan."),
          (8 * DAY - 30, p, "oke ambil"),
          (8 * DAY - 90, o, "Halo Bu Sari, ini rekeningnya ya: (nomor contoh). Kabari kalau sudah."),
          (7 * DAY, p, "udah ya pak, makasih"),
          (3 * DAY, a, "Selamat datang Kak Sari. Kuncinya di resepsionis tower A, tinggal sebut nama.")],
         dict(cost=.052, deal=8 * DAY - 31, trail=[(7 * DAY - 5, "Pemilik", "ditandai DEAL")])),
        ("Kevin Hartono", "warm", "active", dict(
            summary="Mau sewa bulanan tapi punya kucing. Nunggu jawaban boleh atau nggak.", needs="boleh bawa kucing",
            duration="bulanan", people="1 orang", next_step="Jawab soal kucing"),
         [(15 * HOUR, p, "bisa bawa kucing ga ya?"),
          (15 * HOUR - 1, a, "Aku tanyain ke owner dulu ya kak, besok pagi aku kabarin."),
          (2 * HOUR, f, "Pagi Kak Kevin, soal kucingnya aku masih nunggu jawaban owner ya. Begitu ada aku langsung kabarin.")],
         dict(cost=.021, trail=[(15 * HOUR - 3, "AI", "ditanyakan ke pemilik: Boleh bawa kucing?"),
                                (2 * HOUR, "system", "update pagi ke calon terkirim")])),
        ("Promo Dana Kilat", "cold", "blocked", dict(summary="Nawarin pinjaman, bukan calon penyewa.", abuse="spam"),
         [(5 * HOUR, p, "BUTUH DANA CEPAT? cair 5 menit tanpa jaminan"),
          (5 * HOUR - 1, a, "Halo kak, ini admin sewa apartemen. Kalau cari tempat tinggal aku bantu ya."),
          (4 * HOUR, "ignored", "KLIK SEKARANG sebelum kehabisan")],
         dict(cost=.004, strikes=2, reason="dinilai AI: spam", until=-19 * HOUR, trail=[(4 * HOUR, "guard", "diblokir 24 jam: dinilai AI: spam")])),
        ("Laras", "warm", "lost", dict(summary="Akhirnya ambil kos deket kantor.", duration="1 bulan", people="1 orang"),
         [(5 * DAY, p, "sebulan berapa kak"), (5 * DAY - 1, a, "Rp5,8 jt kak, udah semua."),
          (4 * DAY, f, "Halo Kak Laras, masih cari tempat buat sebulan?"), (4 * DAY - 70, p, "makasih kak udah dapet kos deket kantor")],
         dict(cost=.019, followup=4 * DAY, trail=[(4 * DAY - 200, "Pemilik", "ditandai batal")])),
        ("", "cold", "active", dict(summary=""), [(12, p, "p"), (11, a, "Halo kak, ada yang bisa aku bantu?")], dict(cost=.003)),
    ]


NAMES = """Bayu Tika Yoga Rani Hendra Maya Fikri Dewi Agus Intan Reza Putu Lukman Salsa Joko Winda Arif Citra Gilang Nia
Farhan Mega Rizal Ayu Teguh Vina""".split()
QUESTIONS = [("malam ini ada yang kosong?", "Ada kak, semalam Rp380 rb. Buat berapa orang?"),
             ("lokasinya di mana ya", "Di Arunika Park, lima menit dari gerbang tol. Mau buat kapan kak?"),
             ("harga bulanan berapa?", "Rp5,8 jt per bulan, listrik sama wifi udah masuk."),
             ("bisa per jam ga", "Belum bisa per jam kak, paling sebentar semalam."),
             ("ada foto dalemnya?", "Aku mintain ke owner dulu ya kak, nanti aku kirim.")]


def older(rnd):
    """A month of short chats, so that the numbers have something to show."""
    for i, name in enumerate(NAMES):
        ago = int((1.2 + 27 * rnd.random() ** 1.4) * DAY)               # busier lately than a month ago
        ask, answer = QUESTIONS[i % len(QUESTIONS)]
        msgs = [(ago, "prospect", ask), (ago - rnd.choice((.3, .4, .5, .7, 2)), "admin", answer)]
        stage, status, extras = "cold", "active", dict(cost=rnd.uniform(.004, .02))
        if i % 3 == 0:
            stage = "warm"
            msgs += [(ago - 9, "prospect", "berdua, tiga malam"), (ago - 10, "admin", "Bisa kak, totalnya Rp1,14 jt.")]
        if i % 8 == 0:
            stage, status = "hot", "won"
            extras["deal"] = ago - 12
            msgs += [(ago - 12, "prospect", "oke jadi"), (ago - 40, "owner", "Siap, sudah saya catat. Sampai ketemu ya.")]
        yield name, stage, status, dict(summary="Tanya singkat." if stage == "cold" else "Mau tiga malam, berdua."), msgs, extras


def fill(path, now, zone):
    today = datetime.fromtimestamp(now, zone).date()

    def day(n):
        d = today + timedelta(n)
        return f"{d.day} {MONTHS[d.month - 1]}"
    with storage.connect(path) as c:
        for i, (name, stage, status, info, msgs, x) in enumerate([*chats(day), *older(random.Random(4))], 1):
            jid, ts = f"6281000{i:03}@s.whatsapp.net", lambda ago: now - ago * 60
            last = lambda *roles: max((ts(ago) for ago, role, _ in msgs if role in roles), default=None)
            reported = stage if stage != "cold" and info.get("abuse") is None else ""
            c.execute("INSERT INTO leads(jid, phone, name, first_ts, last_in_ts, last_out_ts, stage, reported, booking_ts, status, "
                      "info, summary, cost_usd, note, instruction, strikes, flag_reason, blocked_until, followup_ts) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (jid, f"6281000{i:03}", name, ts(msgs[0][0]), last("prospect", "ignored"), last("admin"), stage, reported,
                       ts(x["deal"]) if "deal" in x else None, status, json.dumps(info), info["summary"], x["cost"], x.get("note"),
                       x.get("instruction"), x.get("strikes", 0), x.get("reason"), ts(x["until"]) if "until" in x else None,
                       ts(x["followup"]) if "followup" in x else None))
            c.executemany("INSERT INTO msgs VALUES (?,?,?,?)", [(jid, ts(ago), role, text) for ago, role, text in msgs])
            c.executemany("INSERT INTO trail VALUES (?,?,?,?)", [(ts(ago), jid, who, what) for ago, who, what in
                                                                 [(msgs[0][0], "system", "lead baru masuk"), *x.get("trail", [])]])
        stays = [(-9, -6, "Airbnb", "", "a1"), (-3, 1, "chat WA", "Sari Wulandari", None), (1, 4, "Airbnb", "", "a2"),
                 (15, 18, "Booking.com", "", "b1"), (24, 27, "Mamikos", "Pak Hadi", None), (27, 34, "Airbnb", "", "a3"),
                 (46, 49, "Airbnb", "", "a4")]
        c.executemany("INSERT INTO bookings(start, end, source, name, note, jid, created, uid) VALUES (?,?,?,?,'',?,?,?)",
                      [(str(today + timedelta(s)), str(today + timedelta(e)), source, name,
                        "6281000005@s.whatsapp.net" if name.startswith("Sari") else None, now, uid)
                       for s, e, source, name, uid in stays])
        c.executemany("INSERT INTO calendars VALUES (?,?,?,?)", [
            ("Airbnb", now - 700, now - 700, ""),
            ("Booking.com", now - 700, now - 9 * 3600, "tidak bisa dibuka (TimeoutError)")])


def bridge(path):
    """The stand-in for the WhatsApp bridge: accepts a message and lets the prospect answer a few seconds later."""
    class Bridge(BaseHTTPRequestHandler):
        def do_POST(self):
            jid = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["chatId"]
            threading.Timer(4, answer, (jid,)).start()
            body = b'{"success": true}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    def answer(jid):
        with storage.connect(path) as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (jid, time.time(), "prospect", "siap, makasih ya"))
            c.execute("UPDATE leads SET last_in_ts=? WHERE jid=?", (time.time(), jid))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Bridge)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/send"


def make(home, port=0, token=""):
    """A leads page over made-up data in the folder `home`, ready for serve_forever()."""
    cfg = yaml.safe_load((REPO / "business.example.yaml").read_text(encoding="utf-8"))
    cfg.update(bridge_url=bridge(home / "leads.db"), page_url=f"http://127.0.0.1:{port}/",
               calendars=[{"name": "Airbnb", "url": "https://example.com/airbnb.ics"},
                          {"name": "Booking.com", "url": "https://example.com/booking.ics"}])
    (home / "business.yaml").write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    os.environ["WA_ADMIN_HOME"] = str(home)
    import server                                            # reads WA_ADMIN_HOME when it is imported
    fill(home / "leads.db", time.time(), server.leads_api.ZONE)
    return server.make_server("127.0.0.1", port, token, [])


def main():
    ap = argparse.ArgumentParser(description="Try the leads page with made-up chats.")
    ap.add_argument("--port", type=int, default=8751)
    ap.add_argument("--token", default="", help="ask for this token first, to see the login form (16 characters or more)")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="wa-admin-demo-", ignore_cleanup_errors=True) as folder:
        srv = make(Path(folder), a.port, a.token)
        print(f"Leads page with made-up chats: http://127.0.0.1:{srv.server_port}  (Ctrl+C stops it)", flush=True)
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            srv.server_close()


if __name__ == "__main__":
    main()
