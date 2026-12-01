"""Laporan pembukaan 09.15 dan pesan saham baru 10.00. Otomatis penuh, tanpa analisis Claude dan tanpa database.

    python -m ihsg.pembukaan --jam 0915      # dari jadwal: dilewati bila di luar jendela waktu (pengaturan.json)
    python -m ihsg.pembukaan --jam 1000      # hanya dikirim bila ada saham baru
    python -m ihsg.pembukaan --jam 0915 --tanggal 2026-11-23 --sampai 09:15 --tanpa-kirim   # uji ulang

09.15: status setiap saham di daftar pagi menurut cara dibuka, ditambah saham baru yang naik kuat sejak dibuka.
10.00: saham baru yang naik 3-7% dengan volume ramai dan masih dekat harga tertinggi pagi.
Aturan pemindaian dari uji data 5 menit Sep-Nov 2026 (lihat config/pengaturan.json -> pembukaan).

Sumber: laporan/<tanggal>-pagi.json (cadangan: snapshot/arsip/<tanggal>-pagi.json), daftar saham likuid dari
snapshot pagi, harga 5 menit dari Yahoo Finance (bisa tertunda beberapa menit).
Hasil disimpan di pembukaan/<tanggal>-<jam>.json untuk rekap sore dan jeda SL.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from datetime import date, time, timedelta

import pandas as pd
import yfinance as yf

from . import aturan
from .susun_laporan import GARIS, _e
from .umum import (AKAR, baca_csv, bulat_bawah, fraksi, hari_bursa, hari_ini, pct, pengaturan, rp, sekarang,
                   tgl_panjang)


# ───────────────────────── data ─────────────────────────
def daftar_pagi(tgl: date, png: dict) -> tuple[list[dict], dict | None, str]:
    """Saham yang dikirim di laporan pagi (saringan dulu, lalu kandidat rebound T1-3), tanpa duplikat."""
    p_lap = AKAR / "laporan" / f"{tgl}-pagi.json"
    p_snap = AKAR / "snapshot" / "arsip" / f"{tgl}-pagi.json"
    snap = json.loads(p_snap.read_text(encoding="utf-8")) if p_snap.exists() else None
    if p_lap.exists():
        lap = json.loads(p_lap.read_text(encoding="utf-8"))
        sar, kd, sumber = lap.get("saringan") or [], lap.get("kandidat", []), "laporan pagi"
    elif snap:
        sar = [x for x in snap.get("saringan", []) if x["skor"] >= png["saringan"]["skor_min"]]
        kd, sumber = snap.get("kandidat", []), "snapshot pagi (laporan pagi belum ada)"
    else:
        return [], None, "daftar pagi belum ada"
    out, ada = [], set()
    for x in sar:
        if x["kode"] not in ada:
            out.append({**x, "jenis": "saringan"})
            ada.add(x["kode"])
    for x in kd:
        if x.get("tier", 9) <= 3 and x["kode"] not in ada:
            out.append({**x, "jenis": "rebound"})
            ada.add(x["kode"])
    return out, snap, sumber


def likuid_cadangan(tgl: date, png: dict) -> list[dict]:
    """Bila snapshot pagi tidak memuat daftar likuid: hitung dari harga harian Yahoo (lebih lambat)."""
    from .ambil_harga import _unduh_kelompok
    kode = [r["kode"] for r in baca_csv("semesta.csv")]
    out = []
    for i in range(0, len(kode), 80):
        data = _unduh_kelompok([f"{k}.JK" for k in kode[i:i + 80]], tgl - timedelta(days=120))
        for s, df in data.items():
            x = df[df.index.date < tgl].rename(columns=str.lower)[["open", "high", "low", "close", "volume"]].copy()
            if len(x) < 30:
                continue
            x["nilai"] = x["close"] * x["volume"]
            d = aturan.indikator(x)
            if aturan.lolos_filter(d, {}, png)[0]:
                out.append({"kode": s[:-3], "close": float(d["close"].iloc[-1]),
                            "vol20": float(d["volume"].iloc[-20:].mean()), "atr14": aturan._f(d["atr14"].iloc[-1])})
    return out


def unduh_5m(kode: list[str], tgl: date, sampai: time | None) -> dict[str, pd.DataFrame]:
    """Bar 5 menit hari `tgl` (waktu WIB); kunci 'IHSG' untuk indeks. sampai: hanya bar sebelum jam ini."""
    periode = "5d" if (hari_ini() - tgl).days <= 4 else "60d"
    simbol = ["^JKSE"] + [f"{k}.JK" for k in kode]
    out: dict[str, pd.DataFrame] = {}
    for i in range(0, len(simbol), 60):
        bag = simbol[i:i + 60]
        try:
            d = yf.download(bag, period=periode, interval="5m", auto_adjust=False, group_by="ticker",
                            progress=False, threads=True)
        except Exception as e:
            print(f"  unduh 5 menit gagal ({bag[0]}..): {e}")
            continue
        if d is None or d.empty:
            continue
        ada = set(d.columns.get_level_values(0))
        for s in bag:
            if s not in ada:
                continue
            x = d[s].dropna(subset=["Close"])
            if x.empty:
                continue
            idx = pd.to_datetime(x.index)
            x.index = idx.tz_convert("Asia/Jakarta").tz_localize(None) if idx.tz is not None else idx
            x = x[x.index.date == tgl]
            if sampai is not None:
                x = x[x.index.time < sampai]
            if not x.empty:
                out["IHSG" if s == "^JKSE" else s.replace(".JK", "")] = x
    return out


# ───────────────────────── penilaian ─────────────────────────
def status_daftar(x: dict, b: pd.DataFrame, png: dict) -> str:
    op, kini = float(b["Open"].iloc[0]), float(b["Close"].iloc[-1])
    lo, hi = float(b["Low"].min()), float(b["High"].max())
    if lo <= float(x["stop_loss"]):
        return "🛑 SL tersentuh"
    sentuh = lo <= float(x["masuk_atas"])
    if sentuh and hi >= float(x["tp1"]):
        return "🎯 zona & TP1 tersentuh"
    if x["jenis"] == "rebound":
        return "✅ zona tersentuh" if sentuh else "⏳ zona belum tersentuh"
    rb = aturan.rencana_buka(float(x["harga_acuan"]), png)
    bm, bl = x.get("buka_masuk") or rb["buka_masuk"], x.get("buka_lewati") or rb["buka_lewati"]
    if "rebound" not in (x.get("setup") or []):          # breakout/momentum: tidak dikejar pagi
        if hi >= float(x["tp1"]):
            return "🎯 TP1 tersentuh (bagi yang memegang)"
        if op >= bl:
            return "📈 breakout dibuka naik: bagi yang memegang, momen ambil untung"
        if op <= bm:
            return "📉 breakout dibuka turun: waspada, jaga SL"
        return "➖ breakout dibuka datar: pantau, tidak dikejar"
    arah = "di atas" if kini >= op else "di bawah"
    if op >= bl:
        return "⛔ dibuka naik: lewati, jangan dikejar"
    if op <= bm:
        return f"✅ dibuka turun: rencana masuk awal · kini {arah} harga buka"
    if kini >= op:
        return "🟢 dibuka datar, bertahan di atas harga buka"
    return "🟡 dibuka datar, di bawah harga buka: tunggu"


def pindai(likuid: list[dict], data: dict[str, pd.DataFrame], kecuali: set[str], a: dict, png: dict) -> list[dict]:
    p = png["pembukaan"]
    hasil = []
    for e in likuid:
        k = e["kode"]
        b = data.get(k)
        if k in kecuali or b is None or len(b) < 2 or not e.get("vol20") or not e.get("close"):
            continue
        op, h = float(b["Open"].iloc[0]), float(b["Close"].iloc[-1])
        lo, hi = float(b["Low"].min()), float(b["High"].max())
        prev = float(e["close"])
        naik, dari_buka = (h / prev - 1) * 100, (h / op - 1) * 100
        volx = float(b["Volume"].sum()) / float(e["vol20"])
        posisi = (h - lo) / (hi - lo) if hi > lo else 0.5
        if not (a["naik_min"] <= naik < a["naik_maks"] and dari_buka >= a["naik_dari_buka_min"]
                and volx >= a["vol_min"] and posisi >= a["posisi_min"]):
            continue
        atr = float(e.get("atr14") or 0) or h * 0.03
        masuk_atas = bulat_bawah(h)
        masuk_bawah = min(bulat_bawah(h - 0.25 * atr), masuk_atas)
        sl = max(bulat_bawah(lo) - fraksi(lo), bulat_bawah(h - p["sl_atr"] * atr))
        if sl >= masuk_bawah:
            sl = masuk_bawah - fraksi(masuk_bawah)
        tp1 = max(bulat_bawah(h + p["tp1_atr"] * atr), masuk_atas + fraksi(masuk_atas))
        tp2 = max(bulat_bawah(h + p["tp2_atr"] * atr), tp1 + fraksi(tp1))
        jarak = masuk_atas - sl
        lot = int(math.floor(png["modal_contoh"] * png["risiko_per_posisi"] / (jarak * 100))) if jarak > 0 else 0
        hasil.append({"kode": k, "harga_acuan": prev, "harga_buka": op, "harga_masuk": h, "chg_pct": round(naik, 2),
                      "dari_buka_pct": round(dari_buka, 2), "vol_x": round(volx, 2), "posisi": round(posisi, 2),
                      "masuk_bawah": masuk_bawah, "masuk_atas": masuk_atas, "stop_loss": sl, "tp1": tp1, "tp2": tp2,
                      "atr": round(atr, 2), "lot_contoh": lot})
    return sorted(hasil, key=lambda x: (-x["vol_x"], x["kode"]))


# ───────────────────────── teks ─────────────────────────
def _baru_html(baru: list[dict], judul: str, catatan: str) -> list[str]:
    t = ["", GARIS, f"🆕 <b>{judul}</b> · {len(baru)} saham"]
    if not baru:
        t.append("Belum ada saham baru yang memenuhi syarat.")
        return t
    t.append(f"<i>{catatan}</i>")
    for i, x in enumerate(baru, 1):
        lot = f"{x['lot_contoh']} lot" if x["lot_contoh"] else "modal contoh < 1 lot"
        t += ["", f"<b>{i}. {x['kode']}</b> · {pct(x['chg_pct'], 1)} dari kemarin · {pct(x['dari_buka_pct'], 1)} dari buka",
              f"   Harga {rp(x['harga_masuk'])} · vol {rp(x['vol_x'], 2)}x rata-rata harian",
              f"   Masuk {rp(x['masuk_bawah'])}–{rp(x['masuk_atas'])} · SL {rp(x['stop_loss'])}",
              f"   TP1 {rp(x['tp1'])} · TP2 {rp(x['tp2'])} · {lot}"]
    return t


def susun_teks(jam: str, tgl: date, data_sampai: str, ihsg: pd.DataFrame | None, snap: dict | None,
               daftar: list[dict], status: dict[str, tuple], sumber: str, baru: list[dict]) -> str:
    judul = "⏱️ <b>IHSG PEMBUKAAN</b>" if jam == "0915" else "🕙 <b>SAHAM BARU 10.00</b>"
    t = [judul, f"{tgl_panjang(tgl)} · data s.d. {data_sampai} WIB"]
    if ihsg is not None and snap and snap.get("ihsg"):
        acuan, kini = float(snap["ihsg"]["close"]), float(ihsg["Close"].iloc[-1])
        t.append(f"<b>IHSG:</b> {rp(kini, 2)} ({pct((kini / acuan - 1) * 100)})")
    if jam == "0915":
        t += ["", GARIS, f"🔎 <b>Daftar pagi</b> · {len(daftar)} saham"]
        if sumber != "laporan pagi":
            t.append(f"<i>Sumber: {_e(sumber)}</i>")
        if not daftar:
            t.append("Tidak ada saham di daftar pagi.")
        for x in daftar:
            s = status.get(x["kode"])
            if not s:
                t.append(f"• <b>{x['kode']}</b>: data 5 menit belum ada")
                continue
            op, kini, st = s
            a = float(x["harga_acuan"])
            t.append(f"• {'⭐ ' if x.get('top_buy') else ''}<b>{x['kode']}</b> buka {rp(op)} ({pct((op / a - 1) * 100, 1)}) · kini {rp(kini)} "
                     f"({pct((kini / a - 1) * 100, 1)})")
            t.append(f"   {st}")
        t += _baru_html(baru, "Saham baru bergerak",
                        "Belum ada di daftar pagi. Sinyal awal sesi: risiko lebih tinggi, SL di bawah low pagi.")
        t += ["", "<i>Pesan 10.00 hanya dikirim bila ada saham baru yang lolos pola 10.00.</i>"]
    else:
        t += _baru_html(baru, "Saham baru (pola 10.00)",
                        "Naik 3–7% dengan volume ramai dan masih dekat harga tertinggi pagi.")
    t += ["", "<i>Bukan sinyal beli. Harga Yahoo bisa tertunda beberapa menit.</i>"]
    return "\n".join(t)


# ───────────────────────── utama ─────────────────────────
def jalankan(jam: str, tgl: date, sampai: time | None, kirim_: bool, simpan: bool) -> dict | None:
    png = pengaturan()
    a = png["pembukaan"][jam]
    daftar, snap, sumber = daftar_pagi(tgl, png)
    likuid = (snap or {}).get("likuid")
    if not likuid:
        print("snapshot pagi tidak memuat daftar likuid; menghitung dari Yahoo (cadangan)")
        likuid = likuid_cadangan(tgl, png)
    jeda = set(((snap or {}).get("jeda_sl") or {}).keys())
    kecuali = {x["kode"] for x in daftar} | jeda
    if jam == "1000":
        p0915 = AKAR / "pembukaan" / f"{tgl}-0915.json"
        if p0915.exists():
            kecuali |= {x["kode"] for x in json.loads(p0915.read_text(encoding="utf-8")).get("baru", [])}

    data = unduh_5m(sorted({e["kode"] for e in likuid} | {x["kode"] for x in daftar}), tgl, sampai)
    ihsg = data.pop("IHSG", None)
    if not data:
        print(f"data 5 menit {tgl} belum tersedia; tidak ada yang dikirim")
        return None
    terakhir = max(b.index[-1] for b in data.values())
    data_sampai = (terakhir + timedelta(minutes=5)).strftime("%H.%M")

    status = {}
    for x in daftar:
        b = data.get(x["kode"])
        if b is not None and len(b):
            status[x["kode"]] = (float(b["Open"].iloc[0]), float(b["Close"].iloc[-1]), status_daftar(x, b, png))
    baru = pindai(likuid, data, kecuali, a, png)
    teks = susun_teks(jam, tgl, data_sampai, ihsg, snap, daftar, status, sumber, baru)
    print(teks)

    hasil = {"tanggal": tgl.isoformat(), "jam": jam, "dibuat_at": sekarang().isoformat(), "data_sampai": data_sampai,
             "sumber_daftar": sumber, "saham_dipindai": len(data), "versi_aturan": png["versi_aturan"],
             "daftar": [{"kode": k, "buka": v[0], "kini": v[1], "status": v[2]} for k, v in status.items()],
             "baru": baru}
    if simpan:
        folder = AKAR / "pembukaan"
        folder.mkdir(exist_ok=True)
        (folder / f"{tgl}-{jam}.json").write_text(json.dumps(hasil, ensure_ascii=False, indent=1), encoding="utf-8")
    if kirim_ and (baru or a.get("kirim_bila_kosong")):
        from .kirim_telegram import kirim
        kirim(teks)
        print("\nterkirim ke Telegram")
    elif kirim_:
        print("\ntidak ada saham baru; pesan tidak dikirim")
    return hasil


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jam", required=True, choices=["0915", "1000"])
    ap.add_argument("--tanggal", help="YYYY-MM-DD (uji ulang); bawaan hari ini")
    ap.add_argument("--sampai", help="HH:MM, hanya pakai bar sebelum jam ini (uji ulang)")
    ap.add_argument("--tanpa-kirim", action="store_true")
    ap.add_argument("--tanpa-simpan", action="store_true")
    ap.add_argument("--paksa", action="store_true", help="kirim walaupun laporan jam ini sudah ada hari ini")
    a = ap.parse_args()
    png = pengaturan()
    tgl = date.fromisoformat(a.tanggal) if a.tanggal else hari_ini()
    if not hari_bursa(tgl):
        print(f"{tgl} bukan hari bursa")
        return
    # Pemicu otomatis: jadwal GitHub, atau push ke branch pemicu dari tugas terjadwal Claude.
    otomatis = os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "push")
    awal, akhir = png["pembukaan"][a.jam]["jendela"]
    if otomatis and not (awal <= sekarang().strftime("%H:%M") <= akhir):
        print(f"pemicu otomatis terlambat: sekarang {sekarang():%H:%M} WIB di luar jendela {awal}-{akhir}; dilewati")
        return
    if not a.paksa and not a.tanggal and (AKAR / "pembukaan" / f"{tgl}-{a.jam}.json").exists():
        print(f"laporan {a.jam} hari ini sudah ada; tidak dikirim ulang (pakai --paksa untuk mengirim lagi)")
        return
    sampai = time.fromisoformat(a.sampai) if a.sampai else None
    jalankan(a.jam, tgl, sampai, not a.tanpa_kirim, not a.tanpa_simpan)


if __name__ == "__main__":
    utama()
