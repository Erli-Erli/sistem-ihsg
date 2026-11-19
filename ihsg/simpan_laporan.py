"""Simpan file laporan dari repositori ke database (dipanggil GitHub Actions saat ada push ke laporan/).

    python -m ihsg.simpan_laporan                 # semua laporan 7 hari terakhir yang baru/berubah
    python -m ihsg.simpan_laporan laporan/x.json  # file tertentu

Peran: data hasil analisis (sinyal.*, berita.skor) memakai claude_analis;
data yang dikumpulkan dari berita (artikel baru, arus asing, peristiwa emiten) memakai etl_penulis.
Laporan yang direvisi (isi file berubah) menggantikan versi lama dan dikirim ulang.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

from .db import sambung
from .umum import AKAR, hari_ini


def _berkas(argv: list[str]) -> list[Path]:
    if argv:
        return [Path(a) if Path(a).is_absolute() else AKAR / a for a in argv]
    batas = hari_ini() - timedelta(days=7)
    out = []
    for p in sorted((AKAR / "laporan").glob("*.json")):
        try:
            if date.fromisoformat(p.name[:10]) >= batas:
                out.append(p)
        except ValueError:
            pass
    return out


def simpan_data_berita(lap: dict) -> None:
    """Bagian yang ditulis peran etl_penulis."""
    if not (lap.get("artikel_baru") or lap.get("asing") or lap.get("peristiwa_emiten")
            or lap.get("status_emiten") or lap.get("peristiwa_baru")):
        return
    with sambung("etl") as kon, kon.cursor() as c:
        for a in lap.get("artikel_baru", []):
            c.execute(
                """INSERT INTO berita.artikel (url, judul, sumber, published_at, ringkasan, kode_terkait)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (url) DO NOTHING""",
                (a["url"], a["judul"], a["sumber"], a.get("published_at"), a.get("ringkasan"),
                 a.get("kode_terkait") or []))
        for a in lap.get("asing", []):
            c.execute(
                """INSERT INTO pasar.asing_harian (kode, tanggal, jenis_pasar, beli, jual, net, peringkat, sumber)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (kode, tanggal, jenis_pasar) DO UPDATE SET beli=EXCLUDED.beli, jual=EXCLUDED.jual,
                     net=EXCLUDED.net, peringkat=EXCLUDED.peringkat, sumber=EXCLUDED.sumber, fetched_at=now()""",
                (a["kode"], a["tanggal"], a["jenis_pasar"], a.get("beli"), a.get("jual"), a["net"],
                 a.get("peringkat"), a["sumber"]))
        for p in lap.get("peristiwa_emiten", []):
            c.execute(
                """INSERT INTO kepemilikan.peristiwa_emiten
                     (kode, jenis, tanggal_umum, tanggal_efektif, tanggal_selesai, detail, url)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (kode, jenis, tanggal_umum) DO UPDATE SET tanggal_efektif=EXCLUDED.tanggal_efektif,
                     tanggal_selesai=EXCLUDED.tanggal_selesai, detail=EXCLUDED.detail, url=EXCLUDED.url""",
                (p["kode"], p["jenis"], p["tanggal_umum"], p.get("tanggal_efektif"), p.get("tanggal_selesai"),
                 p.get("detail"), p.get("url")))
        for s in lap.get("status_emiten", []):
            c.execute(
                """UPDATE master.emiten SET notasi_khusus = COALESCE(%s, notasi_khusus),
                     status_hsc = COALESCE(%s, status_hsc), diperbarui_at = now() WHERE kode = %s""",
                (s.get("notasi_khusus"), s.get("status_hsc"), s["kode"]))
        for p in lap.get("peristiwa_baru", []):
            c.execute(
                """INSERT INTO kalender.peristiwa (tanggal, waktu_wib, nama, kategori, dampak, hasil)
                   VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (tanggal, nama) DO UPDATE SET
                     hasil = COALESCE(EXCLUDED.hasil, kalender.peristiwa.hasil)""",
                (p["tanggal"], p.get("waktu_wib"), p["nama"], p.get("kategori", "pasar"), p.get("dampak", "sedang"),
                 p.get("hasil")))
        kon.commit()


def simpan_analisis(lap: dict, berkas: str, isi_hash: str) -> str:
    """Bagian yang ditulis peran claude_analis. Mengembalikan status."""
    with sambung("analis") as kon, kon.cursor() as c:
        c.execute("SELECT run_id, berkas_hash FROM sinyal.run WHERE tanggal=%s AND sesi=%s",
                  (lap["tanggal"], lap["sesi"]))
        lama = c.fetchone()
        if lama and lama["berkas_hash"] == isi_hash:
            return "sudah ada"
        if lama:
            c.execute("DELETE FROM sinyal.run WHERE run_id=%s", (lama["run_id"],))
        c.execute(
            """INSERT INTO sinyal.run (tanggal, sesi, waktu_run, versi_aturan, versi_instruksi, data_asof,
                                       berkas, commit_sha, berkas_hash)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING run_id""",
            (lap["tanggal"], lap["sesi"], lap["waktu_run"], lap["versi_aturan"], lap["versi_instruksi"],
             lap.get("data_asof"), berkas, os.environ.get("GITHUB_SHA"), isi_hash))
        run_id = c.fetchone()["run_id"]
        for b in lap["skor_blok"]:
            c.execute(
                "INSERT INTO sinyal.skor_blok (run_id, blok, target, skor, keterangan, data_asof) VALUES (%s,%s,%s,%s,%s,%s)",
                (run_id, b["blok"], b.get("target", "IHSG"), b.get("skor"), b.get("keterangan"), lap.get("data_asof")))
        for p in lap["prediksi"]:
            c.execute(
                """INSERT INTO sinyal.prediksi (run_id, target, horizon, tanggal_target, arah, peluang_naik,
                       rentang_bawah, rentang_atas, harga_acuan, volatilitas_tinggi)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (run_id, p["target"], p["horizon"], p["tanggal_target"], p["arah"], p["peluang_naik"],
                 p["rentang_bawah"], p["rentang_atas"], p["harga_acuan"], p["volatilitas_tinggi"]))
        for k in lap["kandidat"]:
            c.execute(
                """INSERT INTO sinyal.kandidat (run_id, tanggal, kode, tier, poin_kriteria, kriteria, harga_acuan,
                       support, sumber_support, masuk_bawah, masuk_atas, stop_loss, tp1, tp2, atr, lot_contoh, label)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (run_id, lap["tanggal"], k["kode"], k["tier"], k["poin_kriteria"], k["kriteria"], k["harga_acuan"],
                 k["support"], k["sumber_support"], k["masuk_bawah"], k["masuk_atas"], k["stop_loss"],
                 k["tp1"], k["tp2"], k["atr"], k["lot_contoh"], k.get("label")))
        # saringan dicatat dari laporan pagi saja (daftar sore hanya pratinjau untuk besok)
        if lap["sesi"] == "pagi" and lap.get("saringan"):
            c.execute("SELECT to_regclass('sinyal.saringan') AS t")
            if c.fetchone()["t"]:
                c.executemany(
                    """INSERT INTO sinyal.saringan (run_id, tanggal, kode, peringkat, setup, skor, alasan, harga_acuan,
                           chg_pct, vol_x, rsi14, masuk_bawah, masuk_atas, stop_loss, tp1, tp2, atr, lot_contoh)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [(run_id, lap["tanggal"], x["kode"], x["peringkat"], x["setup"], x["skor"], x.get("alasan"),
                      x["harga_acuan"], x.get("chg_pct"), x.get("vol_x"), x.get("rsi14"), x["masuk_bawah"],
                      x["masuk_atas"], x["stop_loss"], x["tp1"], x["tp2"], x["atr"], x.get("lot_contoh"))
                     for x in lap["saringan"]])
            else:
                print("  tabel sinyal.saringan belum ada (jalankan sql/003_saringan.sql); saringan tidak dicatat")
        for s in lap.get("skor_berita", []):
            aid = s.get("artikel_id")
            if not aid and s.get("url"):
                c.execute("SELECT id FROM berita.artikel WHERE url=%s", (s["url"],))
                r = c.fetchone()
                aid = r["id"] if r else None
            if not aid:
                continue
            c.execute(
                """INSERT INTO berita.skor (artikel_id, skor, target, alasan, versi_instruksi)
                   VALUES (%s,%s,%s,%s,%s) ON CONFLICT (artikel_id, target, versi_instruksi)
                   DO UPDATE SET skor=EXCLUDED.skor, alasan=EXCLUDED.alasan, dinilai_at=now()""",
                (aid, s["skor"], s.get("target", "IHSG"), s.get("alasan"), lap["versi_instruksi"]))
        c.execute("INSERT INTO sinyal.laporan (run_id, teks) VALUES (%s,%s)", (run_id, lap["teks"]))
        kon.commit()
        return "revisi disimpan" if lama else "disimpan"


def utama() -> None:
    gagal = 0
    for p in _berkas(sys.argv[1:]):
        isi = p.read_bytes()
        h = hashlib.sha256(isi).hexdigest()
        try:
            lap = json.loads(isi)
            rel = str(p.relative_to(AKAR)) if p.is_relative_to(AKAR) else str(p)
            simpan_data_berita(lap)
            print(f"{p.name}: {simpan_analisis(lap, rel, h)}")
        except Exception as e:
            gagal += 1
            print(f"{p.name}: GAGAL ({e.__class__.__name__}: {e})")
    if gagal:
        sys.exit(1)


if __name__ == "__main__":
    utama()
