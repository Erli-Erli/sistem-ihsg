"""Tulis ringkasan data terbaru ke snapshot/terbaru.json untuk dibaca analisis Claude.

    python -m ihsg.snapshot --sesi pagi|siang|sore

Skor yang aturannya mekanis (global, teknikal, asing dari data yang sudah ada), kandidat rebound,
dan saringan harian semua saham likuid dihitung di sini, sehingga Claude tidak menghitung ulang angka.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta

import pandas as pd

from . import aturan
from . import rekap as rekap_mod
from .db import sambung
from .umum import (AKAR, baca_csv, hari_bursa, hari_bursa_berikut, hari_bursa_sebelum, pengaturan,
                   sekarang, tgl_pendek)


def _json(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if hasattr(o, "item"):
        return o.item()
    return float(o) if o.__class__.__name__ == "Decimal" else str(o)


def muat_harga(c, kode: list[str], sampai: date) -> dict[str, pd.DataFrame]:
    c.execute(
        "SELECT kode, tanggal, open, high, low, close, volume, nilai FROM pasar.harga_harian "
        "WHERE kode = ANY(%s) AND tanggal <= %s AND tanggal > %s ORDER BY kode, tanggal",
        (kode, sampai, sampai - timedelta(days=430)),
    )
    rows = c.fetchall()
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    for k in ("open", "high", "low", "close", "nilai"):
        df[k] = pd.to_numeric(df[k], errors="coerce")
    df["tanggal"] = pd.to_datetime(df["tanggal"])
    return {k: aturan.indikator(g.set_index("tanggal").drop(columns="kode")) for k, g in df.groupby("kode")}


def muat_bar(c, kode: list[str], mulai: date, sampai: date) -> dict[str, pd.DataFrame]:
    """Bar harian (open/high/low/close) per kode untuk rentang tanggal."""
    if not kode:
        return {}
    c.execute(
        "SELECT kode, tanggal, open, high, low, close FROM pasar.harga_harian "
        "WHERE kode = ANY(%s) AND tanggal BETWEEN %s AND %s ORDER BY kode, tanggal", (kode, mulai, sampai))
    rows = c.fetchall()
    if not rows:
        return {}
    df = pd.DataFrame(rows)
    for k in ("open", "high", "low", "close"):
        df[k] = pd.to_numeric(df[k], errors="coerce")
    df["tanggal"] = pd.to_datetime(df["tanggal"])
    return {k: g.set_index("tanggal").drop(columns="kode") for k, g in df.groupby("kode")}


def kode_likuid(c, acuan: date, nilai_min: float) -> list[str]:
    """Saringan awal yang murah: rata-rata nilai transaksi ~20 hari bursa >= separuh ambang filter.
    Filter sebenarnya (nilai 20 hari, harga, notasi) tetap dijalankan lewat aturan.lolos_filter."""
    c.execute(
        """SELECT kode FROM pasar.harga_harian WHERE kode <> 'IHSG' AND tanggal > %s AND tanggal <= %s
           GROUP BY kode HAVING avg(COALESCE(nilai, 0)) >= %s""",
        (acuan - timedelta(days=30), acuan, nilai_min / 2))
    return sorted(r["kode"] for r in c.fetchall())


def _bar_ringkas(d: pd.DataFrame, n: int = 5) -> list[dict]:
    out = []
    for t, r in d.tail(n).iterrows():
        out.append({"tanggal": t.date(), "open": r["open"], "high": r["high"], "low": r["low"],
                    "close": r["close"], "chg_pct": round(r["chg_pct"], 2) if pd.notna(r["chg_pct"]) else None})
    return out


def _ringkas_saham(kode: str, d: pd.DataFrame, asing5: dict) -> dict:
    r = d.iloc[-1]
    f = aturan._f
    return {
        "kode": kode, "tanggal": d.index[-1].date(), "close": f(r["close"]),
        "chg_pct": round(f(r["chg_pct"]) or 0, 2), "ma20": f(r["ma20"]), "ma50": f(r["ma50"]),
        "ma200": f(r["ma200"]), "rsi14": round(f(r["rsi14"]) or 0, 1), "atr14": f(r["atr14"]),
        "support": [{"level": round(v, 2), "sumber": s} for v, s in aturan.level_support(d)[:2]],
        "asing_net_5h": asing5.get(kode),
    }


def _intraday(simbol: list[str]) -> dict:
    import yfinance as yf
    out = {}
    for s in simbol:
        try:
            h = yf.Ticker(s).history(period="1d", interval="5m", auto_adjust=False)
            if h is None or h.empty:
                continue
            out[s] = {"waktu": h.index[-1].to_pydatetime().isoformat(), "harga": float(h["Close"].iloc[-1]),
                      "high": float(h["High"].max()), "low": float(h["Low"].min()), "open": float(h["Open"].iloc[0])}
        except Exception as e:
            print(f"intraday {s} gagal: {e}")
    return out


def buat(sesi: str, waktu: datetime | None = None, intraday: bool = True) -> dict:
    png = pengaturan()
    waktu = waktu or sekarang()
    hari = waktu.date()
    snap: dict = {"versi_format": 1, "dibuat_at": waktu, "sesi": sesi, "tanggal": hari,
                  "versi_aturan": png["versi_aturan"], "versi_instruksi": png["versi_instruksi"],
                  "peringatan": []}

    with sambung("analis") as kon, kon.cursor() as c:
        c.execute("SELECT tanggal, keterangan FROM kalender.libur_bursa")
        libur_rows = c.fetchall()
        libur = {r["tanggal"] for r in libur_rows}
        snap["hari_bursa"] = hari_bursa(hari, libur)
        if not snap["hari_bursa"]:
            ket = next((r["keterangan"] for r in libur_rows if r["tanggal"] == hari), "akhir pekan")
            snap["libur"] = ket
            return snap

        # acuan: data harian yang boleh dipakai sesi ini
        acuan = hari if sesi == "sore" else hari_bursa_sebelum(hari, libur)
        target = hari if sesi != "sore" else hari_bursa_berikut(hari, libur)
        snap["tanggal_acuan"] = acuan
        snap["tanggal_target"] = target

        # ── emiten ──
        c.execute("SELECT * FROM master.emiten")
        emiten = {r["kode"]: r for r in c.fetchall()}
        c.execute("SELECT kode FROM master.daftar_pantau WHERE minggu_mulai = "
                  "(SELECT max(minggu_mulai) FROM master.daftar_pantau) ORDER BY peringkat")
        pantau = [r["kode"] for r in c.fetchall()]
        c.execute(
            """SELECT kode, jenis, tanggal_umum, tanggal_selesai, detail FROM kepemilikan.peristiwa_emiten
               WHERE (jenis = 'UMA' AND tanggal_umum >= %s)
                  OR (jenis = 'suspensi' AND (tanggal_selesai IS NULL OR tanggal_selesai >= %s))""",
            (hari - timedelta(days=7), hari),
        )
        aktif = {}
        for r in c.fetchall():
            aktif[r["kode"]] = f"{r['jenis']} {tgl_pendek(r['tanggal_umum'])}"

        semesta = sorted({k for k, e in emiten.items() if e["lq45"] or e["portofolio"]} | set(pantau) | {"IHSG"})
        harga = muat_harga(c, semesta, acuan)
        if "IHSG" not in harga:
            snap["peringatan"].append("Belum ada data harga IHSG di database.")
            return snap
        ihsg = harga["IHSG"]
        if ihsg.index[-1].date() != acuan:
            snap["peringatan"].append(
                f"Data IHSG terakhir {ihsg.index[-1].date()}, seharusnya {acuan}. Angka acuan bisa tertinggal.")

        # ── lebar pasar (LQ45) ──
        naik = turun = 0
        for k, d in harga.items():
            if k != "IHSG" and emiten.get(k, {}).get("lq45") and d.index[-1].date() == ihsg.index[-1].date():
                ch = d["chg_pct"].iloc[-1]
                naik += int(ch > 0)
                turun += int(ch < 0)

        ri = ihsg.iloc[-1]
        f = aturan._f
        snap["ihsg"] = {
            "tanggal": ihsg.index[-1].date(), "close": f(ri["close"]), "chg_pct": round(f(ri["chg_pct"]) or 0, 2),
            "ma20": f(ri["ma20"]), "ma50": f(ri["ma50"]), "ma200": f(ri["ma200"]), "atr14": f(ri["atr14"]),
            "rsi14": round(f(ri["rsi14"]) or 0, 1), "lq45_naik": naik, "lq45_turun": turun,
            "support": [{"level": round(v, 2), "sumber": s} for v, s in aturan.level_support(ihsg)[:3]],
            "bar": _bar_ringkas(ihsg),
        }

        # ── global (data terakhir yang sudah ada saat ini) ──
        c.execute(
            """SELECT DISTINCT ON (simbol) simbol, tanggal, close, perubahan_pct FROM pasar.global_harian
               WHERE tanggal <= %s ORDER BY simbol, tanggal DESC""", (hari,))
        nama_g = {g["simbol"]: g["nama"] for g in baca_csv("global.csv")}
        glob = {r["simbol"]: {"nama": nama_g.get(r["simbol"], r["simbol"]), "tanggal": r["tanggal"],
                              "close": f(r["close"]), "chg": round(f(r["perubahan_pct"]) or 0, 2)}
                for r in c.fetchall()}
        snap["global"] = glob
        tua = [s for s, g in glob.items() if (hari - g["tanggal"]).days > 4]
        if tua:
            snap["peringatan"].append(f"Data global lama (>4 hari): {', '.join(tua)}")

        # ── asing ──
        c.execute(
            """SELECT tanggal, net, beli, jual, sumber FROM pasar.asing_harian
               WHERE kode='TOTAL' AND jenis_pasar='reguler' AND tanggal <= %s ORDER BY tanggal DESC LIMIT 10""",
            (acuan,))
        total_reg = c.fetchall()
        c.execute(
            """SELECT tanggal, net FROM pasar.asing_harian
               WHERE kode='TOTAL' AND jenis_pasar='semua' AND tanggal <= %s ORDER BY tanggal DESC LIMIT 10""",
            (acuan,))
        total_semua = c.fetchall()
        tiga = [acuan]
        while len(tiga) < 3:
            tiga.append(hari_bursa_sebelum(tiga[-1], libur))
        lima = list(tiga)
        while len(lima) < 5:
            lima.append(hari_bursa_sebelum(lima[-1], libur))
        c.execute(
            """SELECT kode, tanggal, jenis_pasar, net, peringkat FROM pasar.asing_harian
               WHERE kode <> 'TOTAL' AND tanggal >= %s AND tanggal <= %s ORDER BY tanggal DESC, net DESC""",
            (min(lima), acuan))
        per_saham = c.fetchall()
        top_beli = sorted({r["kode"] for r in per_saham if r["tanggal"] >= min(tiga) and float(r["net"]) > 0})
        top_jual = sorted({r["kode"] for r in per_saham if r["tanggal"] >= min(tiga) and float(r["net"]) < 0})
        # satu angka per (kode, tanggal): utamakan pasar reguler, lalu semua pasar
        satu: dict[tuple, dict] = {}
        for r in per_saham:
            kunci = (r["kode"], r["tanggal"])
            if kunci not in satu or r["jenis_pasar"] == "reguler":
                satu[kunci] = r
        asing5: dict[str, float] = {}
        for (kode, _), r in satu.items():
            asing5[kode] = asing5.get(kode, 0.0) + float(r["net"])
        snap["asing"] = {
            "total_reguler": [{"tanggal": r["tanggal"], "net": f(r["net"]), "beli": f(r["beli"]),
                               "jual": f(r["jual"]), "sumber": r["sumber"]} for r in total_reg],
            "total_semua": [{"tanggal": r["tanggal"], "net": f(r["net"])} for r in total_semua],
            "top_beli_3h": top_beli, "top_jual_3h": top_jual,
            "per_saham_5h": [{"kode": r["kode"], "tanggal": r["tanggal"], "jenis_pasar": r["jenis_pasar"],
                              "net": f(r["net"]), "peringkat": r["peringkat"]} for r in per_saham],
        }

        # ── berita 24 jam terakhir ──
        c.execute(
            """SELECT a.id, a.judul, a.sumber, a.url, a.published_at, a.kode_terkait,
                      s.skor, s.alasan
               FROM berita.artikel a
               LEFT JOIN LATERAL (SELECT skor, alasan FROM berita.skor
                                  WHERE artikel_id = a.id AND target = 'IHSG'
                                  ORDER BY dinilai_at DESC LIMIT 1) s ON true
               WHERE COALESCE(a.published_at, a.fetched_at) BETWEEN %s AND %s
               ORDER BY COALESCE(a.published_at, a.fetched_at) DESC LIMIT 80""",
            (waktu - timedelta(hours=24), waktu))
        snap["berita"] = [dict(r) for r in c.fetchall()]

        # ── kalender ──
        c.execute("SELECT tanggal, waktu_wib, nama, kategori, dampak, hasil FROM kalender.peristiwa "
                  "WHERE tanggal BETWEEN %s AND %s ORDER BY tanggal, waktu_wib", (hari, hari + timedelta(days=7)))
        peristiwa = [dict(r) for r in c.fetchall()]
        for p in peristiwa:
            p["waktu_wib"] = p["waktu_wib"].strftime("%H:%M") if p["waktu_wib"] else None
        tinggi = aturan.peristiwa_tinggi(peristiwa, waktu)
        snap["peristiwa_7h"] = peristiwa
        snap["peristiwa_tinggi_24j"] = tinggi

        # ── skor otomatis ──
        sg, kg = aturan.skor_global(glob)
        st, kt = aturan.skor_teknikal(ihsg, naik, turun)
        sa, ka = aturan.skor_asing([{"tanggal": r["tanggal"], "net": r["net"]} for r in total_reg],
                                   png["asing_ambang_net_reguler"], acuan)
        snap["skor_otomatis"] = {"global": {"skor": sg, "keterangan": kg},
                                 "teknikal": {"skor": st, "keterangan": kt},
                                 "asing": {"skor": sa, "keterangan": ka,
                                           "catatan": "dihitung ulang di susun_laporan bila Claude menambah data asing"}}

        # ── portofolio & daftar pantau ──
        snap["portofolio"] = [_ringkas_saham(k, harga[k], asing5) for k in sorted(emiten)
                              if emiten[k]["portofolio"] and k in harga]
        snap["daftar_pantau"] = [_ringkas_saham(k, harga[k], asing5) for k in pantau if k in harga]

        # ── rekomendasi beberapa hari terakhir: jeda setelah SL, rekap (sore) ──
        hari_ih = [t.date() for t in ihsg.index if t.date() <= acuan]
        n_jeda, n_rekap = png.get("jeda_setelah_sl_hari", 0), png.get("rekap_hari", 5)
        mulai_rek = hari_ih[max(0, len(hari_ih) - max(n_jeda, n_rekap) - 6)]
        jeda: dict[str, str] = {}
        try:
            rek = rekap_mod.muat_rekomendasi(mulai_rek, acuan)
            bar_rek = muat_bar(c, sorted({r["kode"] for r in rek}), mulai_rek, acuan)
            hasil_rek = rekap_mod.jalankan_semua(rek, bar_rek, png.get("batas_hari_tanpa_tp1") or None)
            if n_jeda and len(hari_ih) >= n_jeda:
                jeda = rekap_mod.kode_jeda(hasil_rek, hari_ih[-n_jeda])
            if sesi == "sore" and len(hari_ih) >= n_rekap:
                awal = hari_ih[-n_rekap]
                snap["rekap"] = {"mulai": awal, "sampai": acuan,
                                 "jenis": rekap_mod.ringkas([h for h in hasil_rek if h["tanggal"] >= awal])}
        except Exception as e:  # rekap tidak boleh menggagalkan snapshot
            snap["peringatan"].append(f"Rekap/jeda SL gagal dihitung: {e.__class__.__name__}: {e}")
        snap["jeda_sl"] = jeda

        # ── kandidat rebound (pagi) ──
        if sesi == "pagi":
            di_bawah_ma50 = f(ri["ma50"]) is not None and float(ri["close"]) < float(ri["ma50"])
            batasi = di_bawah_ma50 or bool(tinggi)
            alasan_batas = []
            if di_bawah_ma50:
                alasan_batas.append("IHSG di bawah MA50")
            if tinggi:
                alasan_batas.append("peristiwa berdampak tinggi 24 jam")
            kandidat, ditolak = [], {}
            for k in sorted(set(k for k, e in emiten.items() if e["lq45"]) | set(pantau)):
                if k not in harga or k == "IHSG":
                    continue
                d = harga[k]
                if d.index[-1].date() != ihsg.index[-1].date():
                    ditolak[k] = "data harga tidak terbaru"
                    continue
                if k in jeda:
                    ditolak[k] = f"dijeda setelah {jeda[k]}"
                    continue
                info = dict(emiten.get(k, {}))
                info["uma_suspensi"] = aktif.get(k)
                ok, why = aturan.lolos_filter(d, info, png)
                if not ok:
                    ditolak[k] = why
                    continue
                kd = aturan.nilai_kandidat(k, d, set(top_beli), png, batasi)
                if kd:
                    kandidat.append(kd)
            kandidat.sort(key=lambda x: (x["tier"], -x["poin_kriteria"], x["kode"]))
            # tier 5 ikut disimpan agar bisa dinilai ulang bila Claude menambah data asing
            snap["kandidat"] = kandidat
            snap["kandidat_batas"] = {"aktif": batasi, "alasan": alasan_batas}
            snap["kandidat_ditolak_filter"] = ditolak

        # ── saringan harian semua saham likuid (pagi: untuk hari ini, sore: untuk besok) ──
        if sesi in ("pagi", "sore"):
            ma20 = f(ri["ma20"])
            ihsg_atas = None if ma20 is None else float(ri["close"]) > ma20
            likuid = kode_likuid(c, acuan, png["filter"]["nilai_min_20h"])
            hs = {k: harga[k] for k in likuid if k in harga}
            hs.update(muat_harga(c, [k for k in likuid if k not in harga], acuan))
            saringan, likuid_daftar = [], []
            for k, d in hs.items():
                if d.index[-1].date() != ihsg.index[-1].date() or k in jeda:
                    continue
                info = dict(emiten.get(k, {}))
                info["uma_suspensi"] = aktif.get(k)
                ok, _ = aturan.lolos_filter(d, info, png)
                if not ok:
                    continue
                # bahan pemindaian intraday 09.15/10.00 (ihsg.pembukaan), tanpa perlu database
                likuid_daftar.append({"kode": k, "close": f(d["close"].iloc[-1]),
                                      "vol20": round(float(d["volume"].iloc[-20:].astype(float).mean())),
                                      "atr14": f(d["atr14"].iloc[-1])})
                x = aturan.nilai_saringan(k, d, ihsg_atas, set(top_beli), png)
                if x:
                    x["nama"] = (emiten.get(k) or {}).get("nama")
                    saringan.append(x)
            snap["saringan"] = aturan.urutkan_saringan(saringan)
            snap["likuid"] = sorted(likuid_daftar, key=lambda x: x["kode"])
            snap["saringan_info"] = {"ihsg_atas_ma20": ihsg_atas, "saham_likuid_dinilai": len(hs),
                                     "berlaku_untuk": target}

        # ── run hari ini yang sudah ada (siang/sore) ──
        if sesi in ("siang", "sore"):
            c.execute(
                """SELECT p.*, h.harga_aktual, h.arah_benar, h.dalam_rentang, h.skor_brier
                   FROM sinyal.prediksi p JOIN sinyal.run r USING (run_id)
                   LEFT JOIN sinyal.hasil h USING (prediksi_id)
                   WHERE r.tanggal = %s AND r.sesi = 'pagi'""", (hari,))
            snap["prediksi_pagi"] = [dict(x) for x in c.fetchall()]
            c.execute(
                """SELECT k.* FROM sinyal.kandidat k WHERE k.tanggal = %s AND k.tier <= 3
                   ORDER BY k.tier, k.kode""", (hari,))
            snap["kandidat_hari_ini"] = [dict(x) for x in c.fetchall()]
            snap["saringan_hari_ini"] = []
            c.execute("SELECT to_regclass('sinyal.saringan') AS t")
            if c.fetchone()["t"]:
                c.execute("SELECT s.* FROM sinyal.saringan s WHERE s.tanggal = %s ORDER BY s.peringkat", (hari,))
                snap["saringan_hari_ini"] = [dict(x) for x in c.fetchall()]
        if sesi == "sore":
            from .evaluasi import ringkasan
            snap["evaluasi"] = ringkasan(c)

    if sesi == "siang" and intraday:
        kode_i = list(dict.fromkeys([x["kode"] for x in snap.get("kandidat_hari_ini", [])]
                                    + [x["kode"] for x in snap.get("saringan_hari_ini", [])]))
        simbol = ["^JKSE"] + [f"{k}.JK" for k in kode_i] + [f"{p['kode']}.JK" for p in snap.get("portofolio", [])]
        snap["intraday"] = _intraday(simbol)
    return snap


def tulis(snap: dict) -> None:
    folder = AKAR / "snapshot"
    (folder / "arsip").mkdir(parents=True, exist_ok=True)
    teks = json.dumps(snap, default=_json, ensure_ascii=False, indent=1)
    (folder / "terbaru.json").write_text(teks, encoding="utf-8")
    (folder / "arsip" / f"{snap['tanggal']}-{snap['sesi']}.json").write_text(teks, encoding="utf-8")


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sesi", required=True, choices=["pagi", "siang", "sore"])
    a = ap.parse_args()
    from .umum import dalam_jendela, dari_jadwal_otomatis
    if dari_jadwal_otomatis() and not dalam_jendela(a.sesi):
        print(f"jadwal otomatis terlambat: sekarang {sekarang():%H:%M} WIB di luar jendela sesi {a.sesi}; snapshot dilewati")
        return
    snap = buat(a.sesi)
    tulis(snap)
    print(f"snapshot {snap['tanggal']} {snap['sesi']}: hari_bursa={snap['hari_bursa']}, "
          f"kandidat T1-3={sum(1 for k in snap.get('kandidat', []) if k['tier'] <= 3)}, "
          f"saringan={len(snap.get('saringan', []))}, peringatan={snap['peringatan'] or '-'}")


if __name__ == "__main__":
    utama()
