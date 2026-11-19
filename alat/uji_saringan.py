"""Cek ulang saringan harian untuk beberapa hari bursa, langsung dari Yahoo Finance (tanpa database).

    python alat/uji_saringan.py 2026-11-03 2026-11-18

Untuk setiap hari: jumlah saham di saringan (memakai data sampai hari bursa sebelumnya), saham likuid
yang naik >= 5% hari itu, dan berapa yang sudah ada di saringan. Di akhir: hasil rata-rata saringan.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ihsg import aturan  # noqa: E402
from ihsg.umum import baca_csv, pengaturan  # noqa: E402


def unduh(kode: list[str], mulai: date, akhir: date) -> dict[str, pd.DataFrame]:
    out = {}
    for i in range(0, len(kode), 80):
        bag = [f"{k}.JK" for k in kode[i:i + 80]]
        d = yf.download(bag, start=mulai.isoformat(), end=(akhir + timedelta(days=1)).isoformat(),
                        auto_adjust=False, group_by="ticker", progress=False, threads=True)
        for s in bag:
            if d is None or d.empty or s not in d.columns.get_level_values(0):
                continue
            x = d[s].dropna(subset=["Close"]).rename(columns=str.lower)
            if len(x) < 30:
                continue
            x.index = pd.to_datetime(x.index).normalize()
            x["nilai"] = x["close"] * x["volume"]
            out[s[:-3]] = aturan.indikator(x[["open", "high", "low", "close", "volume", "nilai"]])
        print(f"  unduh {min(i + 80, len(kode))}/{len(kode)}", file=sys.stderr)
    return out


def utama() -> None:
    awal, akhir = date.fromisoformat(sys.argv[1]), date.fromisoformat(sys.argv[2])
    png = pengaturan()
    kode = [r["kode"] for r in baca_csv("semesta.csv")]
    H = unduh(kode, awal - timedelta(days=430), akhir)
    j = yf.download("^JKSE", start=(awal - timedelta(days=60)).isoformat(),
                    end=(akhir + timedelta(days=1)).isoformat(), auto_adjust=False, progress=False)
    j.columns = j.columns.get_level_values(0)
    j.index = pd.to_datetime(j.index).normalize()
    ma20 = j["Close"].rolling(20).mean()
    hari = [t for t in j.index if awal <= t.date() <= akhir]
    hasil = []
    print("tanggal     IHSG       saringan  naik>=5%  tertangkap")
    for D in hari:
        prev = j.index[j.index < D][-1]
        atas = bool(j["Close"][prev] > ma20[prev])
        daftar, naik = [], []
        for k, d in H.items():
            dp = d[d.index <= prev]
            if len(dp) < 30 or dp.index[-1] != prev or D not in d.index:
                continue
            if not aturan.lolos_filter(dp, {}, png)[0]:
                continue
            chg = (float(d.loc[D, "close"]) / float(dp["close"].iloc[-1]) - 1) * 100
            x = aturan.nilai_saringan(k, dp, atas, set(), png)
            if x and x["skor"] >= png["saringan"]["skor_min"]:
                daftar.append(k)
                hasil.append({"chg": chg, "high": (float(d.loc[D, "high"]) / x["harga_acuan"] - 1) * 100})
            if chg >= 5:
                naik.append((k, chg))
        kena = [f"{k}+{c:.0f}%" for k, c in naik if k in daftar]
        print(f"{D.date()}  {'>MA20' if atas else '<MA20'}  {len(daftar):>9}  {len(naik):>8}  "
              f"{len(kena):>3}  {', '.join(kena)}")
    if hasil:
        h = pd.DataFrame(hasil)
        print(f"\nsaringan: {len(h)} saham-hari | naik >=3%: {(h.chg >= 3).mean():.0%} | "
              f"sentuh +3%: {(h.high >= 3).mean():.0%} | rata-rata: {h.chg.mean():+.2f}%")


if __name__ == "__main__":
    utama()
