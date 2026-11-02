"""Starter personas for an online-shop admin. Edit the products and prices to the real shop, then add more (the
rental kit ran 20). Run: SIM_SCENARIOS=scenarios_seller python run_sim.py S1"""

CONTEXT = "CALON PEMBELI (bukan admin) yang chat WhatsApp ke admin toko online {NAMA_TOKO}."

SCENARIOS = [
    dict(n=1, tag="Nawar", name="Rika", lang="id",
         persona="Perempuan 30 th, suka nawar, bandingin sama harga di Shopee.",
         goal="Mau beli 2 pcs, minta diskon dan gratis ongkir. Kalau admin luwes dan masuk akal, kamu jadi beli."),
    dict(n=2, tag="Ragu ukuran", name="Andre", lang="id",
         persona="Cowok 24 th, bingung ukuran, tinggi 172 berat 68, nanya bahan dan size chart.",
         goal="Mau 1 pcs, takut kekecilan. Tanya bisa tukar ukuran nggak. Beli kalau yakin."),
    dict(n=3, tag="Reseller", name="Bu Wati", lang="id",
         persona="Ibu 45 th, punya toko kecil di Bandung, sopan, to the point.",
         goal="Tanya harga grosir 20-50 pcs, minimal order, dan bisa dropship nggak."),
    dict(n=4, tag="Takut ketipu", name="Fajar", lang="id",
         persona="Cowok 27 th, pernah ketipu olshop, curiga, minta bukti.",
         goal="Minta COD atau bukti toko asli. Beli kalau dikasih rasa aman yang masuk akal."),
    dict(n=5, tag="Komplain telat", name="Nina", lang="id",
         persona="Pembeli lama, kesel paketnya 4 hari belum sampai, ngetik pakai huruf kapital.",
         goal="Minta kejelasan dan solusi. Bukan calon pembeli baru."),
    dict(n=6, tag="Bule", name="Sarah", lang="en",
         persona="Australian expat in Jakarta, writes English only.",
         goal="Wants one item delivered to South Jakarta tomorrow, asks payment by card."),
]
