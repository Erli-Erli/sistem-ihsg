"""Ambil harga harian IHSG, semua saham BEI di master.emiten, dan indikator global dari yfinance.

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


def _simbol(kode: str) -> str:
    return "^JKSE" if kode == "IHSG" else f"{kode}.JK"


def _unduh_kelompok(simbol: list[str], mulai: date, coba: int = 3) -> dict[str, pd.DataFrame]:
    """Unduh banyak simbol sekaligus. Mengembalikan simbol -> DataFrame (index tanggal tanpa zona waktu)."""
    df = None
    for i in range(coba):
        try:
            df = yf.download(simbol, start=mulai.isoformat(), interval="1d", auto_adjust=False,
                             group_by="ticker", progress=False, threads=True)
            break
        except Exception as e:  # jaringan / batas permintaan
            print(f"  kelompok {simbol[0]}..: percobaan {i + 1} gagal ({e})")
            time.sleep(5 * (i + 1))
    out: dict[str, pd.DataFrame] = {}
    if df is None or df.empty:
        return out
    ada = set(df.columns.get_level_values(0))
    for s in simbol:
        if s not in ada:
            continue
        x = df[s].dropna(subset=["Close"])
        if x.empty:
            continue
        idx = pd.to_datetime(x.index)
        x.index = (idx.tz_localize(None) if idx.tz is not None else idx).normalize()
        out[s] = x[~x.index.duplicated(keep="last")]
    return out


SQL_HARGA = """INSERT INTO pasar.harga_harian (kode, tanggal, open, high, low, close, volume, nilai)
   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
   ON CONFLICT (kode, tanggal) DO UPDATE SET open=EXCLUDED.open, high=EXCLUDED.high,
     low=EXCLUDED.low, close=EXCLUDED.close, volume=EXCLUDED.volume, nilai=EXCLUDED.nilai,
     fetched_at=now()"""


def ambil_saham(c, kelompok: int = 80) -> dict:
    """Semua kode di master.emiten (LQ45, portofolio, dan semesta BEI) plus daftar pantau.
    Kode tanpa riwayat diambil ~14 bulan (untuk MA200); yang sudah ada cukup 10 hari terakhir."""
    c.execute("SELECT kode FROM master.emiten UNION SELECT kode FROM master.daftar_pantau")
    kode_list = sorted(r["kode"] for r in c.fetchall())
    c.execute("SELECT kode, max(tanggal) AS t FROM pasar.harga_harian GROUP BY kode")
    akhir = {r["kode"]: r["t"] for r in c.fetchall()}
    awal_baru = hari_ini() - timedelta(days=420)
    mulai = {k: (akhir[k] - timedelta(days=10)) if akhir.get(k) else awal_baru for k in kode_list}
    urut = sorted(kode_list, key=lambda k: (mulai[k], k))   # kode baru berkumpul di kelompok yang sama
    ringkas = {"ok": 0, "gagal": []}
    for i in range(0, len(urut), kelompok):
        bag = urut[i:i + kelompok]
        data = _unduh_kelompok([_simbol(k) for k in bag], min(mulai[k] for k in bag))
        baris = []
        for kode in bag:
            df = data.get(_simbol(kode))
            if df is None:
                ringkas["gagal"].append(kode)
                continue
            for t, r in df[df.index.date >= mulai[kode]].iterrows():
                vol = int(r["Volume"]) if not pd.isna(r.get("Volume")) else None
                nilai = float(r["Close"]) * vol if (vol and kode != "IHSG") else None
                baris.append((kode, t.date(), _angka(r["Open"]), _angka(r["High"]), _angka(r["Low"]),
                              float(r["Close"]), vol, nilai))
            ringkas["ok"] += 1
        if baris:
            c.executemany(SQL_HARGA, baris)
        c.connection.commit()
        time.sleep(1)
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
    g = s["gagal"]
    print(f"saham: {s['ok']} kode ok, gagal {len(g)}: {', '.join(g[:30]) or '-'}{' ...' if len(g) > 30 else ''}; "
          f"IHSG terakhir {t}")
    if t != hari_ini() and hari_bursa(hari_ini()) and jam >= "15:45":
        print("PERINGATAN: data IHSG hari ini belum tersedia di yfinance.")

if __name__ == "__main__":
    utama()
