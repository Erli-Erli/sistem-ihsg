"""Ambil harga harian IHSG, saham, dan indikator global dari yfinance lalu simpan ke database.

    python -m ihsg.ambil_harga                 # saham + global
    python -m ihsg.ambil_harga --global-saja   # pagi: hanya data global
    python -m ihsg.ambil_harga --tunggu 600    # sore: tunggu s.d. 600 detik sampai bar IHSG hari ini muncul
"""
from __future__ import annotations

import argparse
import math
import time
from datetime import date, timedelta

import pandas as pd
import yfinance as yf

from .db import sambung
from .umum import baca_csv, hari_bursa, hari_ini, sekarang


def _riwayat(simbol: str, mulai: date, coba: int = 3) -> pd.DataFrame:
    for i in range(coba):
        try:
            df = yf.Ticker(simbol).history(start=mulai.isoformat(), interval="1d", auto_adjust=False)
            if df is not None and not df.empty:
                df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
                return df[~df.index.duplicated(keep="last")]
        except Exception as e:  # jaringan / format berubah
            print(f"  {simbol}: percobaan {i + 1} gagal ({e})")
        time.sleep(2 * (i + 1))
    return pd.DataFrame()


def _tanggal_terakhir(c, tabel: str, kolom: str, nilai: str) -> date | None:
    c.execute(f"SELECT max(tanggal) AS t FROM {tabel} WHERE {kolom} = %s", (nilai,))
    return c.fetchone()["t"]


def _angka(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else float(x)


def ambil_saham(c) -> dict:
    c.execute("SELECT kode FROM master.emiten WHERE lq45 OR portofolio OR kode='IHSG' "
              "UNION SELECT kode FROM master.daftar_pantau")
    kode_list = sorted(r["kode"] for r in c.fetchall())
    ringkas = {"ok": 0, "gagal": []}
    for kode in kode_list:
        simbol = "^JKSE" if kode == "IHSG" else f"{kode}.JK"
        akhir = _tanggal_terakhir(c, "pasar.harga_harian", "kode", kode)
        mulai = (akhir - timedelta(days=10)) if akhir else (hari_ini() - timedelta(days=420))
        df = _riwayat(simbol, mulai)
        if df.empty:
            ringkas["gagal"].append(kode)
            continue
        baris = []
        for t, r in df.iterrows():
            if pd.isna(r.get("Close")):
                continue
            vol = int(r["Volume"]) if not pd.isna(r.get("Volume")) else None
            nilai = float(r["Close"]) * vol if (vol and kode != "IHSG") else None
            baris.append((kode, t.date(), _angka(r["Open"]), _angka(r["High"]), _angka(r["Low"]),
                          float(r["Close"]), vol, nilai))
        # dikirim sekaligus (pipeline) — jauh lebih cepat dari satu per satu lintas benua
        c.executemany(
            """INSERT INTO pasar.harga_harian (kode, tanggal, open, high, low, close, volume, nilai)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (kode, tanggal) DO UPDATE SET open=EXCLUDED.open, high=EXCLUDED.high,
                 low=EXCLUDED.low, close=EXCLUDED.close, volume=EXCLUDED.volume, nilai=EXCLUDED.nilai,
                 fetched_at=now()""",
            baris,
        )
        c.connection.commit()
        ringkas["ok"] += 1
    return ringkas


def ambil_global(c) -> dict:
    ringkas = {"ok": 0, "gagal": []}
    for g in baca_csv("global.csv"):
        s = g["simbol"]
        akhir = _tanggal_terakhir(c, "pasar.global_harian", "simbol", s)
        mulai = (akhir - timedelta(days=10)) if akhir else (hari_ini() - timedelta(days=420))
        df = _riwayat(s, mulai)
        if df.empty:
            ringkas["gagal"].append(s)
            continue
        df = df.dropna(subset=["Close"])
        df["chg"] = df["Close"].pct_change() * 100
        c.executemany(
            """INSERT INTO pasar.global_harian (simbol, tanggal, close, perubahan_pct)
               VALUES (%s,%s,%s,%s)
               ON CONFLICT (simbol, tanggal) DO UPDATE SET close=EXCLUDED.close,
                 perubahan_pct=COALESCE(EXCLUDED.perubahan_pct, pasar.global_harian.perubahan_pct),
                 fetched_at=now()""",
            [(s, t.date(), float(r["Close"]), _angka(r["chg"])) for t, r in df.iterrows()],
        )
        c.connection.commit()
        ringkas["ok"] += 1
    return ringkas


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--global-saja", action="store_true")
    ap.add_argument("--tunggu", type=int, default=0, help="detik maksimal menunggu bar IHSG hari ini")
    a = ap.parse_args()

    with sambung("etl") as kon, kon.cursor() as c:
        g = ambil_global(c)
        kon.commit()
    print(f"global: {g['ok']} simbol ok, gagal: {g['gagal'] or '-'}")
    if a.global_saja:
        return

    # Tunggu bar IHSG hari ini (cek ringan: hanya ^JKSE), hanya pada jam wajar setelah penutupan.
    # Koneksi database tidak ditahan selama menunggu: Neon menidurkan database yang menganggur.
    jam = sekarang().strftime("%H:%M")
    if a.tunggu and hari_bursa(hari_ini()) and "15:45" <= jam <= "18:00":
        batas = time.time() + a.tunggu
        while True:
            df = _riwayat("^JKSE", hari_ini() - timedelta(days=5), coba=1)
            if not df.empty and df.index[-1].date() == hari_ini():
                break
            if time.time() >= batas:
                break
            print("  bar IHSG hari ini belum ada, tunggu 120 detik...")
            time.sleep(120)

    with sambung("etl") as kon, kon.cursor() as c:
        s = ambil_saham(c)
        kon.commit()
        t = _tanggal_terakhir(c, "pasar.harga_harian", "kode", "IHSG")
    print(f"saham: {s['ok']} kode ok, gagal: {s['gagal'] or '-'}; IHSG terakhir {t}")
    if t != hari_ini() and hari_bursa(hari_ini()) and jam >= "15:45":
        print("PERINGATAN: data IHSG hari ini belum tersedia di yfinance.")

if __name__ == "__main__":
    utama()
