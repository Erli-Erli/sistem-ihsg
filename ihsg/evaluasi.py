"""Nilai prediksi dan kandidat yang datanya sudah lengkap, lalu ringkas ketepatannya.

    python -m ihsg.evaluasi            # nilai yang belum dinilai
    python -m ihsg.evaluasi --ringkas  # cetak ringkasan saja
"""
from __future__ import annotations

import argparse
import json
import math

import pandas as pd

from . import aturan
from .db import sambung


def nilai_prediksi(c) -> int:
    c.execute(
        """SELECT p.* , hh.close AS aktual FROM sinyal.prediksi p
           JOIN pasar.harga_harian hh ON hh.kode = p.target AND hh.tanggal = p.tanggal_target
           LEFT JOIN sinyal.hasil h USING (prediksi_id)
           WHERE h.prediksi_id IS NULL""")
    n = 0
    for p in c.fetchall():
        aktual, acuan = float(p["aktual"]), float(p["harga_acuan"])
        naik = aktual > acuan
        arah_benar = None if p["arah"] == "netral" else ((p["arah"] == "naik") == naik)
        dalam = None
        if p["rentang_bawah"] is not None:
            dalam = float(p["rentang_bawah"]) <= aktual <= float(p["rentang_atas"])
        brier = (float(p["peluang_naik"]) - (1.0 if naik else 0.0)) ** 2
        c.execute(
            """INSERT INTO sinyal.hasil (prediksi_id, harga_aktual, naik_aktual, arah_benar, dalam_rentang, skor_brier)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (prediksi_id) DO NOTHING""",
            (p["prediksi_id"], aktual, naik, arah_benar, dalam, round(brier, 4)))
        n += 1
    return n


def nilai_kandidat(c) -> int:
    c.execute(
        """SELECT k.* FROM sinyal.kandidat k LEFT JOIN sinyal.hasil_kandidat h USING (kandidat_id)
           WHERE h.kandidat_id IS NULL ORDER BY k.tanggal""")
    belum = c.fetchall()
    n = 0
    for k in belum:
        c.execute(
            """SELECT tanggal, open, high, low, close FROM pasar.harga_harian
               WHERE kode = %s AND tanggal >= %s ORDER BY tanggal LIMIT 5""", (k["kode"], k["tanggal"]))
        bar = pd.DataFrame(c.fetchall())
        if len(bar) < 5 or bar["tanggal"].iloc[0] != k["tanggal"]:
            continue
        h = aturan.simulasi_kandidat(k, bar)
        if h is None:
            continue
        c.execute(
            """INSERT INTO sinyal.hasil_kandidat (kandidat_id, zona_tersentuh, harga_masuk, hasil_pertama, hari_ke, hasil_r)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (kandidat_id) DO NOTHING""",
            (k["kandidat_id"], h["zona_tersentuh"], h["harga_masuk"], h["hasil_pertama"], h["hari_ke"], h["hasil_r"]))
        n += 1
    return n


def _me(p: float, n: int) -> float:
    return 1.96 * math.sqrt(p * (1 - p) / n) if n else float("nan")


def ringkasan(c) -> dict:
    """Ketepatan prediksi IHSG per horizon vs pembanding, dan hasil kandidat per tier."""
    c.execute(
        """SELECT p.horizon, p.arah, p.peluang_naik, p.harga_acuan, p.tanggal_target,
                  h.naik_aktual, h.arah_benar, h.dalam_rentang, h.skor_brier
           FROM sinyal.prediksi p JOIN sinyal.hasil h USING (prediksi_id)
           WHERE p.target = 'IHSG' ORDER BY p.tanggal_target""")
    rows = c.fetchall()
    c.execute("SELECT tanggal, close FROM pasar.harga_harian WHERE kode='IHSG' ORDER BY tanggal")
    ih = pd.DataFrame(c.fetchall())
    arah_kemarin = {}
    if not ih.empty:
        ih["close"] = ih["close"].astype(float)
        ih["naik"] = ih["close"].diff() > 0
        ih["naik_sebelum"] = ih["naik"].shift()
        arah_kemarin = dict(zip(ih["tanggal"], ih["naik_sebelum"]))

    out: dict = {"prediksi": {}, "kandidat": {}}
    for hz in sorted({r["horizon"] for r in rows}):
        rr = [r for r in rows if r["horizon"] == hz]
        n = len(rr)
        berarah = [r for r in rr if r["arah_benar"] is not None]
        benar = sum(1 for r in berarah if r["arah_benar"])
        tepat = benar / len(berarah) if berarah else None
        naik_rate = sum(1 for r in rr if r["naik_aktual"]) / n
        sama = [r for r in rr if arah_kemarin.get(r["tanggal_target"]) is not None]
        persist = (sum(1 for r in sama if bool(arah_kemarin[r["tanggal_target"]]) == r["naik_aktual"]) / len(sama)
                   if sama else None)
        rent = [r for r in rr if r["dalam_rentang"] is not None]
        out["prediksi"][hz] = {
            "n": n, "n_berarah": len(berarah), "benar": benar,
            "ketepatan": round(tepat, 4) if tepat is not None else None,
            "margin_error": round(_me(tepat, len(berarah)), 4) if tepat is not None else None,
            "dalam_rentang": round(sum(1 for r in rent if r["dalam_rentang"]) / len(rent), 4) if rent else None,
            "brier": round(sum(float(r["skor_brier"]) for r in rr) / n, 4),
            "pembanding": {"selalu_naik": round(naik_rate, 4),
                           "sama_dengan_kemarin": round(persist, 4) if persist is not None else None,
                           "brier_selalu_50": 0.25},
        }

    c.execute(
        """SELECT k.tier, h.hasil_pertama, h.hasil_r FROM sinyal.kandidat k
           JOIN sinyal.hasil_kandidat h USING (kandidat_id)""")
    kr = c.fetchall()
    for t in sorted({r["tier"] for r in kr}):
        x = [r for r in kr if r["tier"] == t]
        masuk = [float(r["hasil_r"]) for r in x if r["hasil_r"] is not None]
        out["kandidat"][f"tier_{t}"] = {
            "n": len(x), "masuk": len(masuk),
            "rata_r": round(sum(masuk) / len(masuk), 3) if masuk else None,
            "menang": round(sum(1 for v in masuk if v > 0) / len(masuk), 3) if masuk else None,
        }
    return out


def teks_mingguan(r: dict) -> str:
    """Ringkasan untuk Telegram (Sabtu). Hanya dibaca: aturan tidak diubah dari sini."""
    t = ["EVALUASI MINGGUAN (kumulatif sejak awal)"]
    nama = {"penutupan_hari_ini": "Prediksi pagi", "penutupan_besok": "Prediksi sore"}
    for hz, e in r["prediksi"].items():
        if e.get("ketepatan") is None:
            continue
        p = e["pembanding"]
        t.append(f"{nama.get(hz, hz)}: {e['benar']}/{e['n_berarah']} benar "
                 f"({round(e['ketepatan'] * 100)}% ±{round(e['margin_error'] * 100)}%)")
        t.append(f"  pembanding: selalu naik {round(p['selalu_naik'] * 100)}%"
                 + (f", sama dgn kemarin {round(p['sama_dengan_kemarin'] * 100)}%" if p['sama_dengan_kemarin'] is not None else ""))
        t.append(f"  Brier {e['brier']} (tebak 50% = 0,25) | dalam rentang {round((e['dalam_rentang'] or 0) * 100)}%")
    if r["kandidat"]:
        t.append("Kandidat rebound (hasil dalam R):")
        for tier, k in r["kandidat"].items():
            if k["masuk"]:
                t.append(f"  {tier.replace('_', ' ').title()}: {k['masuk']} masuk, rata-rata {k['rata_r']}R, "
                         f"menang {round(k['menang'] * 100)}%")
    if len(t) == 1:
        t.append("Belum ada prediksi yang dinilai.")
    t.append("Catatan: di bawah ~60 hari, selisih dengan pembanding belum bisa disimpulkan.")
    return "\n".join(t)


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ringkas", action="store_true", help="cetak ringkasan saja, tanpa menilai")
    ap.add_argument("--kirim", action="store_true", help="kirim ringkasan mingguan ke Telegram")
    a = ap.parse_args()
    with sambung("analis") as kon, kon.cursor() as c:
        if not a.ringkas:
            n1, n2 = nilai_prediksi(c), nilai_kandidat(c)
            kon.commit()
            print(f"dinilai: {n1} prediksi, {n2} kandidat")
        r = ringkasan(c)
    print(json.dumps(r, indent=1, default=str))
    if a.kirim:
        from .kirim_telegram import kirim
        kirim(teks_mingguan(r))
        print("ringkasan mingguan terkirim")


if __name__ == "__main__":
    utama()
