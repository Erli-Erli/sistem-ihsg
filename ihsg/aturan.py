"""Aturan skor Fase 1 (versi_aturan di config/pengaturan.json).

Semua angka ambang di sini adalah titik awal yang ditetapkan SEBELUM melihat hasil.
Mengubahnya = menaikkan versi_aturan dan mencatat alasannya (evaluasi kuartalan).
"""
from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from .umum import WIB, bulat_atas, bulat_bawah, fraksi, pct, rp, rp_singkat, tgl_pendek


# ───────────────────────── indikator ─────────────────────────
def indikator(df: pd.DataFrame) -> pd.DataFrame:
    """df: index tanggal, kolom open/high/low/close/volume/nilai (urut naik)."""
    d = df.copy()
    c = d["close"]
    d["ma20"] = c.rolling(20).mean()
    d["ma50"] = c.rolling(50).mean()
    d["ma200"] = c.rolling(200).mean()
    selisih = c.diff()
    naik = selisih.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    turun = (-selisih.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rs = naik / turun.replace(0, np.nan)
    d["rsi14"] = 100 - 100 / (1 + rs)
    d.loc[turun == 0, "rsi14"] = 100.0
    tr = pd.concat([d["high"] - d["low"], (d["high"] - c.shift()).abs(), (d["low"] - c.shift()).abs()], axis=1).max(axis=1)
    d["atr14"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    d["low10"] = d["low"].rolling(10).min()
    d["low20"] = d["low"].rolling(20).min()
    d["high20"] = d["high"].rolling(20).max()
    if "nilai" in d:
        d["nilai20"] = d["nilai"].rolling(20, min_periods=15).mean()
    d["chg_pct"] = c.pct_change() * 100
    return d


def _f(x) -> float | None:
    if x is None:
        return None
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _tanggal_low(d: pd.DataFrame, n: int) -> date:
    return d["low"].iloc[-n:].idxmin().date()


def level_support(d: pd.DataFrame) -> list[tuple[float, str]]:
    """Level di bawah (atau sama dengan) harga terakhir, urut dari yang terdekat."""
    r = d.iloc[-1]
    calon = []
    if _f(r["low10"]) is not None:
        calon.append((float(r["low10"]), f"low {tgl_pendek(_tanggal_low(d, 10))}"))
    for k, nama in (("ma50", "MA50"), ("ma200", "MA200")):
        if _f(r[k]) is not None:
            calon.append((float(r[k]), nama))
    if _f(r["low20"]) is not None:
        calon.append((float(r["low20"]), f"low20 {tgl_pendek(_tanggal_low(d, 20))}"))
    di_bawah = [(v, s) for v, s in calon if v <= float(r["close"])]
    # buang level ganda (low10 == low20)
    unik, dilihat = [], set()
    for v, s in sorted(di_bawah, key=lambda x: -x[0]):
        if round(v, 2) not in dilihat:
            unik.append((v, s))
            dilihat.add(round(v, 2))
    return unik


# ───────────────────────── skor blok ─────────────────────────
def skor_global(g: dict) -> tuple[int, str]:
    """g: simbol -> {'chg': %, 'close': x}. Arah syarat +1/+2 dibalik untuk -1/-2."""
    ch = lambda s: _f((g.get(s) or {}).get("chg"))
    eido, spx, ndx, tnx = ch("EIDO"), ch("^GSPC"), ch("^IXIC"), ch("^TNX")
    if eido is None and spx is None and ndx is None:
        return 0, "data global belum ada"
    e = eido if eido is not None else 0.0
    p2 = eido is not None and e > 2.5 and tnx is not None and tnx < 0
    m2 = eido is not None and e < -2.5 and tnx is not None and tnx > 0
    p1 = e > 1 or (spx is not None and ndx is not None and spx > 0 and ndx > 0)
    m1 = e < -1 or (spx is not None and ndx is not None and spx < 0 and ndx < 0)
    if p2:
        s = 2
    elif m2:
        s = -2
    elif p1 and not m1:
        s = 1
    elif m1 and not p1:
        s = -1
    else:
        s = 0
    yld = (g.get("^TNX") or {}).get("close")
    ket = f"EIDO {pct(eido, 1)}, Nasdaq {pct(ndx, 1)}, S&P {pct(spx, 1)}"
    if yld is not None:
        ket += f", yield AS {rp(yld, 2)}%" + (" naik" if (tnx or 0) > 0 else " turun" if (tnx or 0) < 0 else "")
    return s, ket


def skor_asing(total_reguler: list[dict], ambang: float, acuan: date) -> tuple[int, str]:
    """total_reguler: [{'tanggal': date, 'net': Rp}] pasar reguler TOTAL, urutan bebas.
    acuan: hari bursa yang dianggap 'kemarin' (pagi) atau 'hari ini' (sore)."""
    rows = sorted([r for r in total_reguler if r["tanggal"] <= acuan], key=lambda r: r["tanggal"], reverse=True)
    if not rows or rows[0]["tanggal"] != acuan:
        return 0, f"data asing {tgl_pendek(acuan)} belum ada"
    net = float(rows[0]["net"])
    tiga = rows[:3]
    beruntun = len(tiga) == 3 and _berurutan([r["tanggal"] for r in tiga])
    if beruntun and all(float(r["net"]) > 0 for r in tiga):
        s = 2
    elif beruntun and all(float(r["net"]) < 0 for r in tiga):
        s = -2
    elif net > ambang:
        s = 1
    elif net < -ambang:
        s = -1
    else:
        s = 0
    kata = "beli" if net > 0 else "jual"
    ket = f"{tgl_pendek(acuan)} net {kata} reguler {rp_singkat(abs(net))}"
    if abs(s) == 2:
        ket += f", 3 hari net {kata}"
    return s, ket


def _berurutan(tgl: list[date]) -> bool:
    """True jika tanggal (menurun) adalah hari bursa berturut-turut."""
    from .umum import hari_bursa_sebelum
    return all(hari_bursa_sebelum(tgl[i]) == tgl[i + 1] for i in range(len(tgl) - 1))


def skor_teknikal(ihsg: pd.DataFrame, naik: int | None, turun: int | None) -> tuple[int, str]:
    r = ihsg.iloc[-1]
    c, m20, m50 = float(r["close"]), _f(r["ma20"]), _f(r["ma50"])
    if m20 is None:
        return 0, "riwayat belum cukup untuk MA20"
    lebar = (naik or 0) - (turun or 0)
    if m50 is not None and c > m20 and c > m50 and lebar > 0:
        s = 2
    elif m50 is not None and c < m20 and c < m50 and lebar < 0:
        s = -2
    elif c > m20:
        s = 1
    elif c < m20:
        s = -1
    else:
        s = 0
    ket = f"{'di atas' if c > m20 else 'di bawah'} MA20 {rp(m20, 0)}"
    if m50 is not None:
        ket += f", {'di atas' if c > m50 else 'di bawah'} MA50 {rp(m50, 0)}"
    if naik is not None:
        ket += f"; LQ45 naik {naik}/turun {turun}"
    return s, ket


def skor_berita(skor: list[float], ambang: tuple[float, float]) -> tuple[int, str]:
    if not skor:
        return 0, "belum ada berita yang dinilai"
    rata = sum(skor) / len(skor)
    a1, a2 = ambang
    s = 2 if rata > a2 else 1 if rata > a1 else -2 if rata < -a2 else -1 if rata < -a1 else 0
    return s, f"rata-rata {rp(rata, 2)} dari {len(skor)} berita"


# ───────────────────────── gabungan & prediksi ─────────────────────────
def peristiwa_tinggi(peristiwa: list[dict], waktu_run: datetime) -> list[dict]:
    """Peristiwa berdampak tinggi sejak awal hari ini s.d. 24 jam ke depan."""
    awal = datetime.combine(waktu_run.date(), time(0, 0), WIB)
    akhir = waktu_run + timedelta(hours=24)
    hasil = []
    for p in peristiwa:
        if p["dampak"] != "tinggi":
            continue
        t = p["tanggal"] if isinstance(p["tanggal"], date) else date.fromisoformat(p["tanggal"])
        w = p.get("waktu_wib") or "09:00"
        w = w if isinstance(w, time) else time.fromisoformat(str(w)[:5])
        dt = datetime.combine(t, w, WIB)
        if awal <= dt <= akhir:
            hasil.append(p)
    return hasil


def prediksi(skor: dict, bobot: dict, png: dict, close: float, atr: float, ada_peristiwa: bool) -> dict:
    gab = sum(skor[b] * bobot[b] for b in bobot)
    lo, hi = png["batas_peluang"]
    p = min(max(0.5 + gab * png["peluang_per_skor"], lo), hi)
    if ada_peristiwa:
        p = 0.5 + (p - 0.5) / 2
    lebar = png["atr_rentang"] * atr * (png["pengali_rentang_peristiwa"] if ada_peristiwa else 1.0)
    p = round(p, 4)
    return {
        "gabungan": round(gab, 4),
        "peluang_naik": p,
        "arah": "naik" if p > 0.5 else "turun" if p < 0.5 else "netral",
        "rentang_bawah": round(close - lebar, 2),
        "rentang_atas": round(close + lebar, 2),
        "harga_acuan": round(close, 2),
        "volatilitas_tinggi": ada_peristiwa,
    }


# ───────────────────────── kandidat rebound ─────────────────────────
def lolos_filter(d: pd.DataFrame, info: dict, png: dict) -> tuple[bool, str]:
    r = d.iloc[-1]
    f = png["filter"]
    if len(d) < 30:
        return False, "riwayat kurang"
    if (_f(r.get("nilai20")) or 0) < f["nilai_min_20h"]:
        return False, "nilai transaksi < Rp10 M"
    if float(r["close"]) <= f["harga_min"]:
        return False, "harga <= Rp200"
    if info.get("notasi_khusus"):
        return False, f"notasi {info['notasi_khusus']}"
    if info.get("status_hsc"):
        return False, "HSC"
    if info.get("uma_suspensi"):
        return False, info["uma_suspensi"]
    return True, ""


def nilai_kandidat(kode: str, d: pd.DataFrame, asing_top: set[str], png: dict,
                   batasi: bool) -> dict | None:
    """Hitung poin, tier, dan level harga. d sudah lewat indikator() dan berakhir di hari bursa terakhir."""
    if len(d) < 22:
        return None
    r, r1 = d.iloc[-1], d.iloc[-2]
    close, atr = float(r["close"]), _f(r["atr14"])
    if not atr or atr <= 0:
        return None

    lv = level_support(d)
    if not lv:
        return None
    support, sumber = lv[0]

    kriteria = []
    if _f(r["ma200"]) is not None and close > float(r["ma200"]):
        kriteria.append("tren")
    rsi3 = d["rsi14"].iloc[-3:].min()
    turun = d["close"].diff()
    turun3_kemarin = bool((turun.iloc[-3:] < 0).all())
    turun3_sebelum = bool((turun.iloc[-4:-1] < 0).all())
    if (_f(rsi3) is not None and rsi3 < 30) or turun3_kemarin or turun3_sebelum:
        kriteria.append("jenuh_jual")
    if close > float(r1["close"]) and close > (float(r["high"]) + float(r["low"])) / 2:
        kriteria.append("pantulan")
    if close - support <= atr:
        kriteria.append("dekat_support")
    if kode in asing_top:
        kriteria.append("asing")

    # Zona tetap menempel ke support. Uji 1.2 (zona dekat penutupan) lebih sering masuk tetapi
    # hasilnya tidak lebih baik (lebih buruk di Agu-Nov 2026), jadi tidak dipakai.
    masuk_bawah = bulat_bawah(support)
    masuk_atas = max(bulat_bawah(support + 0.5 * atr), masuk_bawah)
    sl = bulat_bawah(support - 0.5 * atr)
    if sl >= masuk_bawah:
        sl = masuk_bawah - fraksi(masuk_bawah)
    masuk = masuk_atas
    jarak = masuk - sl
    tp1 = masuk + 1.5 * jarak
    m20 = _f(r["ma20"])
    if m20 is not None and masuk < m20 < tp1:
        tp1 = m20
    tp1 = max(bulat_bawah(tp1), masuk + fraksi(masuk))
    tp2 = masuk + 2.5 * jarak
    h20 = _f(r["high20"])
    if h20 is not None and masuk < h20 < tp2:
        tp2 = h20
    tp2 = max(bulat_bawah(tp2), tp1 + fraksi(tp1))
    lot = int(math.floor(png["modal_contoh"] * png["risiko_per_posisi"] / (jarak * 100)))

    kd = {
        "kode": kode, "kriteria": kriteria,
        "harga_acuan": round(close, 2), "support": round(support, 2), "sumber_support": sumber,
        "masuk_bawah": masuk_bawah, "masuk_atas": masuk_atas, "stop_loss": sl,
        "tp1": tp1, "tp2": tp2, "atr": round(atr, 2), "lot_contoh": lot,
    }
    return tetapkan_tier(kd, batasi)


def rencana_buka(close: float, png: dict) -> dict:
    """Batas harga pembukaan: dibuka turun > p% -> masuk awal; naik > p% -> lewati; di antaranya tunggu 09.15.
    Dasar: uji data 5 menit Sep-Nov 2026 (rebound yang dibuka turun paling baik dibeli di awal;
    yang dibuka naik lalu turun lagi ke zona cenderung terus turun)."""
    p = png.get("rencana_buka_pct", 1.0) / 100
    return {"buka_masuk": bulat_bawah(close * (1 - p)), "buka_lewati": bulat_atas(close * (1 + p))}


def tetapkan_tier(kd: dict, batasi: bool) -> dict:
    """Poin = jumlah kriteria. 5→T1, 4→T2, 3→T3, 2→T4 (hanya dicatat), 0–1→T5 (dibuang).
    batasi=True (IHSG < MA50 atau ada peristiwa tinggi 24 jam): tier terbaik T3, semua 'pantau saja'."""
    poin = len(kd["kriteria"])
    tier = {5: 1, 4: 2, 3: 3, 2: 4}.get(poin, 5)
    if batasi and tier < 3:
        tier = 3
    label = []
    if tier == 3 or (batasi and tier <= 4):
        label.append("pantau saja")
    if kd["harga_acuan"] > kd["support"] + kd["atr"]:
        label.append("sudah telat, jangan dikejar")
    kd.update({"tier": tier, "poin_kriteria": poin, "label": "; ".join(label) or None})
    return kd


def jalankan_posisi(k: dict, bar: pd.DataFrame, batas_hari: int | None = None, maks_hari: int = 5,
                    harga_masuk: float | None = None) -> dict:
    """Jalankan satu rekomendasi pada bar harian mulai hari berlakunya (boleh kurang dari maks_hari).

    Masuk hanya di hari pertama: di harga pembukaan bila sudah di zona, atau di batas atas zona
    (harga_masuk diisi untuk sinyal intraday yang masuk di harga saat sinyal).
    Hari masuk: SL diperiksa; TP hanya dihitung bila masuk di harga pembukaan (urutan harga diketahui).
    TP1 dan SL di hari yang sama: dianggap SL (konservatif).
    Setelah TP1: setengah posisi dijual, stop sisa ke harga masuk; sisa keluar di TP2, harga masuk,
    atau penutupan hari terakhir. batas_hari: bila TP1 belum tercapai sampai penutupan hari ke-n, keluar.
    Hasil 'selesai' False berarti posisi masih berjalan (data belum cukup)."""
    bar = bar.iloc[:maks_hari]
    kosong = {"zona_tersentuh": False, "harga_masuk": None, "hari_ke": None, "hasil_r": None, "kena_tp2": False}
    if len(bar) == 0:
        return {**kosong, "hasil_pertama": "belum", "selesai": False}
    b0 = bar.iloc[0]
    sl, tp1, tp2, atas = float(k["stop_loss"]), float(k["tp1"]), float(k["tp2"]), float(k["masuk_atas"])
    if harga_masuk is not None:
        masuk, dari_buka = float(harga_masuk), False
    else:
        if float(b0["low"]) > atas:
            return {**kosong, "hasil_pertama": "tidak_masuk", "selesai": True}
        masuk = min(float(b0["open"]), atas)
        dari_buka = float(b0["open"]) <= atas
    if masuk <= sl:
        return {**kosong, "zona_tersentuh": True, "hasil_pertama": "tidak_masuk", "hari_ke": 0, "selesai": True}
    R = masuk - sl

    def hasil(pertama, hari, r, selesai=True, tp2_=False):
        return {"zona_tersentuh": True, "harga_masuk": round(masuk, 2), "hasil_pertama": pertama, "hari_ke": hari,
                "hasil_r": round(r, 3) if r is not None else None, "kena_tp2": tp2_, "selesai": selesai}

    tp1_hari = None
    for i in range(len(bar)):
        b = bar.iloc[i]
        lo, hi, op, cl = float(b["low"]), float(b["high"]), float(b["open"]), float(b["close"])
        if tp1_hari is None:
            if lo <= sl:
                keluar = sl if i == 0 else min(op, sl)   # gap turun di bawah SL: keluar di open
                return hasil("SL", i, (keluar - masuk) / R)
            if hi >= tp1 and (i > 0 or dari_buka):
                tp1_hari = i      # sisa posisi dinilai mulai hari berikutnya
                continue
            if batas_hari and i == batas_hari - 1:
                return hasil("waktu", i, (cl - masuk) / R)
        else:
            separuh = 0.5 * (tp1 - masuk) / R
            if lo <= masuk:
                return hasil("TP1", tp1_hari, separuh)
            if hi >= tp2:
                return hasil("TP1", tp1_hari, separuh + 0.5 * (tp2 - masuk) / R, tp2_=True)
    akhir = float(bar.iloc[-1]["close"])
    selesai = len(bar) >= maks_hari
    if tp1_hari is not None:
        return hasil("TP1", tp1_hari, 0.5 * (tp1 - masuk) / R + 0.5 * (akhir - masuk) / R, selesai)
    return hasil("waktu" if selesai else "berjalan", len(bar) - 1, (akhir - masuk) / R, selesai)


def simulasi_kandidat(k: dict, bar: pd.DataFrame, batas_hari: int | None = None) -> dict | None:
    """Nilai kandidat setelah 5 hari bursa (lihat jalankan_posisi). None bila data belum 5 hari."""
    if len(bar) < 5:
        return None
    return jalankan_posisi(k, bar, batas_hari)


def _simulasi_lama(k: dict, bar: pd.DataFrame) -> dict | None:
    """Versi 1.0 (disimpan untuk pembanding uji)."""
    if len(bar) < 5:
        return None
    bar = bar.iloc[:5]
    b0 = bar.iloc[0]
    sl, tp1, tp2 = float(k["stop_loss"]), float(k["tp1"]), float(k["tp2"])
    if float(b0["low"]) > float(k["masuk_atas"]):
        return {"zona_tersentuh": False, "harga_masuk": None, "hasil_pertama": "tidak_masuk", "hari_ke": None, "hasil_r": None}
    masuk = min(float(b0["open"]), float(k["masuk_atas"]))
    if masuk <= sl:
        return {"zona_tersentuh": True, "harga_masuk": None, "hasil_pertama": "tidak_masuk", "hari_ke": 0, "hasil_r": None}
    R = masuk - sl

    if float(b0["low"]) <= sl:
        return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "SL", "hari_ke": 0, "hasil_r": -1.0}

    for i in range(1, 5):
        b = bar.iloc[i]
        lo, hi = float(b["low"]), float(b["high"])
        if lo <= sl:
            keluar = min(float(b["open"]), sl)  # gap turun di bawah SL: keluar di open
            return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "SL", "hari_ke": i,
                    "hasil_r": round((keluar - masuk) / R, 3)}
        if hi >= tp1:
            separuh = 0.5 * (tp1 - masuk) / R
            # sisa posisi: mulai hari berikutnya (hari yang sama: tidak diketahui urutannya)
            for j in range(i + 1, 5):
                bj = bar.iloc[j]
                if float(bj["low"]) <= masuk:
                    return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "TP1", "hari_ke": i,
                            "hasil_r": round(separuh, 3)}
                if float(bj["high"]) >= tp2:
                    return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "TP1", "hari_ke": i,
                            "hasil_r": round(separuh + 0.5 * (tp2 - masuk) / R, 3)}
            akhir = float(bar.iloc[4]["close"])
            return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "TP1", "hari_ke": i,
                    "hasil_r": round(separuh + 0.5 * (akhir - masuk) / R, 3)}
    akhir = float(bar.iloc[4]["close"])
    return {"zona_tersentuh": True, "harga_masuk": masuk, "hasil_pertama": "waktu", "hari_ke": 4,
            "hasil_r": round((akhir - masuk) / R, 3)}


# ───────────────────────── saringan harian (versi_aturan 1.1) ─────────────────────────
# Tiga setup yang diuji ulang pada data Nov 2025–Nov 2026 (lihat alat/uji_saringan.py):
#   rebound  : jenuh jual ekstrem (RSI14 sangat rendah atau turun tajam 20 hari)
#   breakout : tutup di atas high 20 hari sebelumnya, volume melonjak, tutup dekat high
#   momentum : RSI14 tinggi, naik tajam 5 hari, tutup dekat high
# Rebound lebih baik saat IHSG lemah (di bawah MA20) dan buruk saat IHSG kuat (saham jatuh sendirian).
# Breakout/momentum lebih baik saat IHSG di atas MA20.
SETUP_NAMA = {"rebound": "Rebound", "breakout": "Breakout", "momentum": "Momentum"}


def nilai_saringan(kode: str, d: pd.DataFrame, ihsg_atas_ma20: bool | None, asing_top: set[str],
                   png: dict) -> dict | None:
    """Nilai satu saham untuk saringan harian. d sudah lewat indikator() dan berakhir di hari acuan.
    Mengembalikan None bila tidak ada setup yang cocok."""
    s = png["saringan"]
    if len(d) < 25:
        return None
    r = d.iloc[-1]
    close, atr, rsi = float(r["close"]), _f(r["atr14"]), _f(r["rsi14"])
    if not atr or atr <= 0:
        return None
    chg1 = _f(r["chg_pct"]) or 0.0
    rentang = float(r["high"]) - float(r["low"])
    posisi = (close - float(r["low"])) / rentang if rentang > 0 else 0.5
    vol20 = _f(d["volume"].iloc[-21:-1].astype(float).mean())
    volx = round(float(r["volume"]) / vol20, 2) if vol20 else 0.0
    high20_sebelum = float(d["high"].iloc[-21:-1].max())
    naik5 = (close / float(d["close"].iloc[-6]) - 1) * 100
    naik20 = (close / float(d["close"].iloc[-21]) - 1) * 100

    setup = []
    if (rsi is not None and rsi <= s["rebound_rsi_maks"]) or naik20 <= s["rebound_turun20_pct"]:
        setup.append("rebound")
    if (close >= high20_sebelum and volx >= s["breakout_vol_x"] and chg1 >= s["breakout_naik_pct"]
            and posisi >= s["posisi_tutup_min"]):
        setup.append("breakout")
    if (rsi is not None and rsi >= s["momentum_rsi_min"] and naik5 >= s["momentum_naik5_pct"]
            and posisi >= s["posisi_tutup_min"]):
        setup.append("momentum")
    if not setup:
        return None

    skor, alasan = 2, []
    if "rebound" in setup:
        alasan.append(f"RSI {rp(rsi or 0, 0)}, 20 hari {pct(naik20, 0)}")
        if ihsg_atas_ma20 is False:
            skor += 1
            alasan.append("IHSG lemah (rebound lebih sering berhasil)")
        elif ihsg_atas_ma20:
            skor -= 1
            alasan.append("IHSG kuat tapi saham ini jatuh sendiri")
        if chg1 < 0:
            skor += 1
            alasan.append("kemarin masih turun")
    else:
        alasan.append(f"5 hari {pct(naik5, 0)}, RSI {rp(rsi or 0, 0)}")
        if ihsg_atas_ma20:
            skor += 1
            alasan.append("IHSG di atas MA20")
        if len(setup) > 1:
            skor += 1
    if volx >= s["vol_kuat_x"]:
        skor += 1
        alasan.append(f"volume {rp(volx, 1)}x rata-rata")
    if kode in asing_top:
        skor += 1
        alasan.append("masuk top beli asing")

    # Level: masuk di sekitar/di bawah penutupan kemarin (jangan kejar gap naik),
    # stop loss dan target dalam kelipatan ATR.
    masuk_atas = bulat_bawah(close)
    masuk_bawah = min(bulat_bawah(close - s["masuk_atr"] * atr), masuk_atas)
    sl = bulat_bawah(masuk_bawah - s["sl_atr"] * atr)
    if sl >= masuk_bawah:
        sl = masuk_bawah - fraksi(masuk_bawah)
    tp1 = max(bulat_bawah(masuk_atas + s["tp1_atr"] * atr), masuk_atas + fraksi(masuk_atas))
    tp2 = max(bulat_bawah(masuk_atas + s["tp2_atr"] * atr), tp1 + fraksi(tp1))
    jarak = masuk_atas - sl
    lot = int(math.floor(png["modal_contoh"] * png["risiko_per_posisi"] / (jarak * 100))) if jarak > 0 else 0

    return {
        "kode": kode, "setup": setup, "skor": skor, "alasan": "; ".join(alasan),
        "harga_acuan": round(close, 2), "chg_pct": round(chg1, 2), "vol_x": round(volx, 2),
        "rsi14": round(rsi, 1) if rsi is not None else None, "atr": round(atr, 2),
        "nilai20": round(_f(r.get("nilai20")) or 0),
        "masuk_bawah": masuk_bawah, "masuk_atas": masuk_atas, "stop_loss": sl, "tp1": tp1, "tp2": tp2,
        "lot_contoh": lot, "asing": kode in asing_top, **rencana_buka(close, png),
    }


def urutkan_saringan(daftar: list[dict]) -> list[dict]:
    """Skor tertinggi dulu; bila sama, volume relatif lalu nilai transaksi terbesar."""
    return sorted(daftar, key=lambda x: (-x["skor"], -x["vol_x"], -x["nilai20"], x["kode"]))
