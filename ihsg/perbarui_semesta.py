"""Perbarui config/semesta.csv (semua saham BEI) dari penyaring Yahoo Finance. Jalankan manual, lalu commit.

    python -m ihsg.perbarui_semesta
"""
from __future__ import annotations

import csv
import time

import yfinance as yf
from yfinance import EquityQuery

from .umum import CONFIG


def utama() -> None:
    q = EquityQuery("eq", ["exchange", "JKT"])
    data: dict[str, tuple[str, str]] = {}
    awal = 0
    while True:
        r = yf.screen(q, size=250, offset=awal, sortField="intradaymarketcap", sortAsc=False)
        isi = r.get("quotes", [])
        for x in isi:
            kode = x["symbol"].replace(".JK", "")
            if kode.isalpha() and len(kode) == 4:
                data[kode] = ((x.get("shortName") or x.get("longName") or "").strip(), x.get("sector") or "")
        if len(isi) < 250:
            break
        awal += 250
        time.sleep(1)
    if len(data) < 500:
        raise SystemExit(f"hanya {len(data)} saham ditemukan; semesta.csv tidak diubah")
    lama = {r["kode"] for r in csv.DictReader(open(CONFIG / "semesta.csv", encoding="utf-8"))}
    with open(CONFIG / "semesta.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["kode", "nama", "sektor"])
        for kode in sorted(data):
            w.writerow([kode, *data[kode]])
    baru = sorted(set(data) - lama)
    print(f"semesta: {len(data)} saham; baru: {', '.join(baru) or '-'}")


if __name__ == "__main__":
    utama()
