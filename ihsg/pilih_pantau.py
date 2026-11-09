"""Pilih daftar pantau 7 saham untuk minggu berjalan (dijalankan Senin pagi, atau bila minggu ini belum ada).

Aturan: saham LQ45 di luar portofolio yang lolos filter wajib, diurutkan menurut beli bersih asing
dalam 5 hari bursa terakhir (Fase 1: dari daftar 10 teratas di berita), maksimal 2 saham per sektor.
Bila data asing kurang, sisa tempat diisi saham dengan nilai transaksi 20 hari terbesar.

    python -m ihsg.pilih_pantau [--paksa]
"""
from __future__ import annotations

import argparse
from datetime import timedelta

from . import aturan
from .db import sambung
from .snapshot import muat_harga
from .umum import hari_bursa_sebelum, hari_ini, pengaturan


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--paksa", action="store_true")
    a = ap.parse_args()
    png = pengaturan()
    hari = hari_ini()
    senin = hari - timedelta(days=hari.weekday())

    with sambung("etl") as kon, kon.cursor() as c:
        c.execute("SELECT count(*) AS n FROM master.daftar_pantau WHERE minggu_mulai=%s", (senin,))
        if c.fetchone()["n"] and not a.paksa:
            print(f"daftar pantau minggu {senin} sudah ada")
            return
        c.execute("SELECT tanggal FROM kalender.libur_bursa")
        libur = {r["tanggal"] for r in c.fetchall()}
        acuan = hari_bursa_sebelum(hari, libur)
        lima = [acuan]
        while len(lima) < 5:
            lima.append(hari_bursa_sebelum(lima[-1], libur))

        c.execute("SELECT * FROM master.emiten WHERE lq45 AND NOT portofolio")
        emiten = {r["kode"]: r for r in c.fetchall()}
        harga = muat_harga(c, list(emiten), acuan)

        c.execute("""SELECT kode, tanggal, jenis_pasar, net FROM pasar.asing_harian
                     WHERE kode <> 'TOTAL' AND tanggal BETWEEN %s AND %s""", (min(lima), acuan))
        satu = {}
        for r in c.fetchall():
            k = (r["kode"], r["tanggal"])
            if k not in satu or r["jenis_pasar"] == "reguler":
                satu[k] = r
        net5: dict[str, float] = {}
        for (kode, _), r in satu.items():
            net5[kode] = net5.get(kode, 0.0) + float(r["net"])

        lolos = []
        for k, d in harga.items():
            ok, _ = aturan.lolos_filter(d, dict(emiten[k]), png)
            if ok:
                lolos.append((k, net5.get(k), float(d["nilai20"].iloc[-1] or 0)))
        urut = sorted([x for x in lolos if (x[1] or 0) > 0], key=lambda x: -x[1])
        urut += sorted([x for x in lolos if not (x[1] or 0) > 0], key=lambda x: -x[2])

        pilih, per_sektor = [], {}
        for k, net, nilai in urut:
            s = emiten[k]["sektor"]
            if per_sektor.get(s, 0) >= png["pantau_maks_per_sektor"]:
                continue
            alasan = f"beli bersih asing 5 hari Rp{net / 1e9:,.0f} M" if (net or 0) > 0 else \
                f"pengisi: nilai transaksi 20 hari Rp{nilai / 1e9:,.0f} M"
            pilih.append((k, alasan))
            per_sektor[s] = per_sektor.get(s, 0) + 1
            if len(pilih) >= png["pantau_jumlah"]:
                break

        c.execute("DELETE FROM master.daftar_pantau WHERE minggu_mulai=%s", (senin,))
        for i, (k, alasan) in enumerate(pilih, 1):
            c.execute("INSERT INTO master.daftar_pantau (minggu_mulai, kode, peringkat, alasan) VALUES (%s,%s,%s,%s)",
                      (senin, k, i, alasan))
        kon.commit()
    print(f"daftar pantau {senin}: " + ", ".join(k for k, _ in pilih))


if __name__ == "__main__":
    utama()
