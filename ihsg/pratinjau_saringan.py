"""Kirim pratinjau saringan harian ke Telegram, dihitung langsung dari Yahoo Finance.
Tidak membaca atau menulis database, dan tidak membuat laporan; aman dijalankan kapan saja.

    python -m ihsg.pratinjau_saringan             # hitung lalu kirim
    python -m ihsg.pratinjau_saringan --tanpa-kirim

Basis data: penutupan hari bursa terakhir yang sudah final (bar hari ini dipakai hanya setelah 16.00 WIB).
Data asing dan notasi khusus tidak ikut dinilai di sini.
"""
from __future__ import annotations

import argparse
from datetime import timedelta

import pandas as pd

from . import aturan
from .ambil_harga import _unduh_kelompok
from .susun_laporan import _saringan_html
from .umum import baca_csv, hari_ini, pengaturan, sekarang, tgl_panjang, tgl_pendek


def _rapikan(df: pd.DataFrame) -> pd.DataFrame:
    x = df.rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].copy()
    x["nilai"] = x["close"] * x["volume"]
    return x


def hitung() -> tuple[list[dict], dict]:
    png = pengaturan()
    mulai = hari_ini() - timedelta(days=430)
    ih = _unduh_kelompok(["^JKSE"], mulai).get("^JKSE")
    if ih is None or ih.empty:
        raise SystemExit("data IHSG tidak tersedia")
    batas = hari_ini() if sekarang().strftime("%H:%M") >= "16:00" else hari_ini() - timedelta(days=1)
    ih = ih[ih.index.date <= batas]
    acuan = ih.index[-1]
    ma20 = ih["Close"].rolling(20).mean().iloc[-1]
    ihsg_atas = None if pd.isna(ma20) else bool(ih["Close"].iloc[-1] > ma20)

    kode = [r["kode"] for r in baca_csv("semesta.csv")]
    daftar, dinilai = [], 0
    for i in range(0, len(kode), 80):
        data = _unduh_kelompok([f"{k}.JK" for k in kode[i:i + 80]], mulai)
        for s, df in data.items():
            d = aturan.indikator(_rapikan(df[df.index <= acuan]))
            if len(d) < 30 or d.index[-1] != acuan:
                continue
            if not aturan.lolos_filter(d, {}, png)[0]:
                continue
            dinilai += 1
            x = aturan.nilai_saringan(s[:-3], d, ihsg_atas, set(), png)
            if x and x["skor"] >= png["saringan"]["skor_min"]:
                daftar.append(x)
    daftar = aturan.urutkan_saringan(daftar)
    if png["saringan"].get("maks_tampil"):
        daftar = daftar[:png["saringan"]["maks_tampil"]]
    for n, x in enumerate(daftar, 1):
        x["peringkat"] = n
    return daftar, {"ihsg_atas_ma20": ihsg_atas, "saham_likuid_dinilai": dinilai, "acuan": acuan.date()}


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tanpa-kirim", action="store_true")
    a = ap.parse_args()
    daftar, info = hitung()
    t = ["🔎 <b>PRATINJAU SARINGAN</b> (kirim manual)",
         f"Data penutupan {tgl_panjang(info['acuan'])} · dibuat {sekarang():%H.%M} WIB",
         "<i>Belum termasuk data asing dan berita. Daftar resmi ada di laporan pagi.</i>"]
    t += _saringan_html(daftar, f"Saringan dari data {tgl_pendek(info['acuan'])}", info)
    t += ["", "<i>Bukan sinyal beli. Masih diuji.</i>"]
    teks = "\n".join(t)
    print(teks)
    if not a.tanpa_kirim:
        from .kirim_telegram import kirim
        kirim(teks)
        print("\npratinjau terkirim ke Telegram")


if __name__ == "__main__":
    utama()
