"""Rekap rekomendasi yang benar-benar dikirim, dan daftar saham yang dijeda setelah kena SL.

Sumber rekomendasi adalah file di repositori (tidak bergantung pada tabel database):
  - laporan/<tanggal>-pagi.json : kandidat rebound Tier 1-3 (aturan 1.0 hanya 3 teratas) dan saringan
  - pembukaan/<tanggal>-<jam>.json : saham baru dari pemindaian 09.15 / 10.00 (masuk di harga saat sinyal)
Harga harian dibaca pemanggil (snapshot) dari database.
"""
from __future__ import annotations

import json
from datetime import date

import pandas as pd

from . import aturan
from .umum import AKAR

JENIS_URUT = ["Top Buy", "Saringan rebound", "Saham baru 09.15", "Saham baru 10.00", "Rebound LQ45"]


def muat_rekomendasi(mulai: date, sampai: date) -> list[dict]:
    out: list[dict] = []
    kolom = ("kode", "masuk_atas", "stop_loss", "tp1", "tp2")
    for p in sorted((AKAR / "laporan").glob("*-pagi.json")):
        try:
            t = date.fromisoformat(p.name[:10])
        except ValueError:
            continue
        if not (mulai <= t <= sampai):
            continue
        lap = json.loads(p.read_text(encoding="utf-8"))
        kd = [k for k in lap.get("kandidat", []) if k.get("tier", 9) <= 3]
        if lap.get("versi_aturan") == "1.0":
            kd = kd[:3]
        out += [{"tanggal": t, "jenis": "Rebound LQ45", **{c: k[c] for c in kolom}} for k in kd]
        # sejak 1.3 breakout/momentum tidak disarankan dibeli pagi, jadi tidak disimulasikan sebagai posisi
        out += [{"tanggal": t, "jenis": "Saringan rebound", **{c: x[c] for c in kolom}}
                for x in lap.get("saringan") or [] if "rebound" in (x.get("setup") or [])]
        # Top Buy dicatat juga sebagai jenis sendiri (sudah termasuk di "Saringan rebound")
        out += [{"tanggal": t, "jenis": "Top Buy", **{c: x[c] for c in kolom}}
                for x in lap.get("saringan") or [] if x.get("top_buy")]
    folder = AKAR / "pembukaan"
    if folder.exists():
        for p in sorted(folder.glob("*.json")):
            try:
                t = date.fromisoformat(p.name[:10])
            except ValueError:
                continue
            if not (mulai <= t <= sampai):
                continue
            isi = json.loads(p.read_text(encoding="utf-8"))
            jam = isi.get("jam", "")
            nama = f"Saham baru {jam[:2]}.{jam[2:]}" if len(jam) == 4 else "Saham baru"
            out += [{"tanggal": t, "jenis": nama, "harga_masuk": x["harga_masuk"], **{c: x[c] for c in kolom}}
                    for x in isi.get("baru", [])]
    return out


def jalankan_semua(rek: list[dict], bar_per_kode: dict[str, pd.DataFrame], batas_hari: int | None) -> list[dict]:
    """bar_per_kode: kode -> DataFrame harian (index tanggal, kolom open/high/low/close) urut naik."""
    hasil = []
    for r in rek:
        b = bar_per_kode.get(r["kode"])
        bar = b[b.index.date >= r["tanggal"]] if b is not None else pd.DataFrame()
        if len(bar) and bar.index[0].date() != r["tanggal"]:
            bar = pd.DataFrame()          # tidak ada data di hari berlakunya (suspensi / data belum masuk)
        h = aturan.jalankan_posisi(r, bar, batas_hari, harga_masuk=r.get("harga_masuk"))
        tgl_sl = bar.index[h["hari_ke"]].date() if h["hasil_pertama"] == "SL" else None
        persen = None
        if h["hasil_r"] is not None and h["harga_masuk"]:
            persen = h["hasil_r"] * (h["harga_masuk"] - float(r["stop_loss"])) / h["harga_masuk"] * 100
        hasil.append({**r, **h, "tanggal_sl": tgl_sl, "hasil_pct": round(persen, 2) if persen is not None else None})
    return hasil


def kode_jeda(hasil: list[dict], sejak: date) -> dict[str, str]:
    """Saham yang kena SL pada atau setelah `sejak` -> keterangan, untuk dikeluarkan dari daftar."""
    out: dict[str, date] = {}
    for h in hasil:
        if h["jenis"] == "Top Buy":      # sudah dihitung lewat "Saringan rebound"
            continue
        t = h.get("tanggal_sl")
        if t and t >= sejak and (h["kode"] not in out or t > out[h["kode"]]):
            out[h["kode"]] = t
    return {k: f"SL {t.day}/{t.month}" for k, t in sorted(out.items())}


def ringkas(hasil: list[dict]) -> dict:
    out = {}
    for jenis in JENIS_URUT + sorted({h["jenis"] for h in hasil} - set(JENIS_URUT)):
        x = [h for h in hasil if h["jenis"] == jenis]
        if not x:
            continue
        hp = lambda s: sum(1 for h in x if h["hasil_pertama"] == s)
        selesai = [h["hasil_pct"] for h in x if h["selesai"] and h["hasil_pct"] is not None]
        jalan = [h["hasil_pct"] for h in x if not h["selesai"] and h["hasil_pct"] is not None]
        out[jenis] = {
            "dikirim": len(x), "tidak_masuk": hp("tidak_masuk"), "target": hp("TP1"),
            "tp2": sum(1 for h in x if h.get("kena_tp2")), "sl": hp("SL"), "waktu": hp("waktu"),
            "berjalan": sum(1 for h in x if not h["selesai"] and h["hasil_pertama"] != "TP1"),
            "rata_selesai_pct": round(sum(selesai) / len(selesai), 2) if selesai else None,
            "rata_berjalan_pct": round(sum(jalan) / len(jalan), 2) if jalan else None,
        }
    return out
