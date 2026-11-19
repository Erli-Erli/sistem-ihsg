"""Isi tabel master dan kalender dari folder config/. Aman dijalankan berulang.

    python -m ihsg.seed
"""
from __future__ import annotations

from .db import sambung
from .umum import baca_csv


def utama() -> None:
    with sambung("etl") as kon, kon.cursor() as c:
        for r in baca_csv("emiten.csv"):
            c.execute(
                """INSERT INTO master.emiten (kode, nama, sektor, lq45, portofolio)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT (kode) DO UPDATE SET nama=EXCLUDED.nama, sektor=EXCLUDED.sektor,
                       lq45=EXCLUDED.lq45, portofolio=EXCLUDED.portofolio, diperbarui_at=now()""",
                (r["kode"], r["nama"], r["sektor"], r["lq45"] == "true", r["portofolio"] == "true"),
            )
        # semua saham BEI (config/semesta.csv) untuk saringan harian; baris LQ45/portofolio di atas tidak diubah
        c.executemany(
            "INSERT INTO master.emiten (kode, nama, sektor) VALUES (%s,%s,%s) ON CONFLICT (kode) DO NOTHING",
            [(r["kode"], r["nama"], r["sektor"] or None) for r in baca_csv("semesta.csv")],
        )
        # saham yang keluar dari config dianggap keluar LQ45 / portofolio
        kode = [r["kode"] for r in baca_csv("emiten.csv")]
        c.execute(
            "UPDATE master.emiten SET lq45=false, portofolio=false, diperbarui_at=now() "
            "WHERE NOT (kode = ANY(%s)) AND (lq45 OR portofolio)",
            (kode,),
        )
        sumber = [("yfinance", "https://finance.yahoo.com", "yfinance")]
        sumber += [(r["nama"], r["url"], "rss") for r in baca_csv("rss.csv")]
        for s in sumber:
            c.execute(
                "INSERT INTO master.sumber (nama, url, jenis) VALUES (%s,%s,%s) "
                "ON CONFLICT (nama) DO UPDATE SET url=EXCLUDED.url, jenis=EXCLUDED.jenis",
                s,
            )
        for r in baca_csv("libur.csv"):
            c.execute(
                "INSERT INTO kalender.libur_bursa (tanggal, keterangan, status) VALUES (%s,%s,%s) "
                "ON CONFLICT (tanggal) DO UPDATE SET keterangan=EXCLUDED.keterangan, status=EXCLUDED.status",
                (r["tanggal"], r["keterangan"], r["status"]),
            )
        for r in baca_csv("peristiwa.csv"):
            c.execute(
                "INSERT INTO kalender.peristiwa (tanggal, waktu_wib, nama, kategori, dampak) "
                "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (tanggal, nama) DO UPDATE SET "
                "waktu_wib=EXCLUDED.waktu_wib, kategori=EXCLUDED.kategori, dampak=EXCLUDED.dampak",
                (r["tanggal"], r["waktu_wib"] or None, r["nama"], r["kategori"], r["dampak"]),
            )
        kon.commit()
    print(f"seed selesai: {len(kode)} kode, {len(sumber)} sumber")


if __name__ == "__main__":
    utama()
