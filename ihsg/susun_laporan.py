"""Gabungkan snapshot + masukan Claude menjadi file laporan (laporan/YYYY-MM-DD-sesi.json).

    python -m ihsg.susun_laporan masukan/2026-11-10-pagi.json

Claude hanya memberi penilaian (skor berita, angka asing dari berita, catatan).
Semua perhitungan skor, peluang, rentang, dan tier dilakukan di sini dengan aturan yang sama
setiap kali, lalu teks laporan untuk Telegram disusun otomatis.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import date, datetime, timedelta

from . import aturan
from .umum import (AKAR, WIB, pct, pengaturan, rp, rp_singkat, sekarang, tgl_panjang, tgl_pendek)

BLOK = ["global", "asing", "teknikal", "berita"]
JUDUL = {"pagi": "PAGI", "siang": "SIANG", "sore": "SORE"}


class MasukanSalah(ValueError):
    pass


def _d(x) -> date:
    return x if isinstance(x, date) else date.fromisoformat(str(x)[:10])


def _dt(x) -> datetime | None:
    if not x:
        return None
    t = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=WIB)


def periksa_masukan(m: dict, snap: dict) -> list[str]:
    salah = []
    if m.get("tanggal") != snap.get("tanggal"):
        salah.append(f"tanggal masukan {m.get('tanggal')} ≠ snapshot {snap.get('tanggal')}")
    if m.get("sesi") != snap.get("sesi"):
        salah.append(f"sesi masukan {m.get('sesi')} ≠ snapshot {snap.get('sesi')}")
    for i, b in enumerate(m.get("skor_berita", [])):
        if b.get("skor") not in (-2, -1, 0, 1, 2):
            salah.append(f"skor_berita[{i}]: skor harus bilangan bulat -2..2")
        if not b.get("artikel_id") and not (b.get("url") and b.get("judul")):
            salah.append(f"skor_berita[{i}]: perlu artikel_id, atau url + judul")
    for i, a in enumerate(m.get("asing", [])):
        if a.get("jenis_pasar") not in ("reguler", "negosiasi", "semua"):
            salah.append(f"asing[{i}]: jenis_pasar harus reguler/negosiasi/semua")
        if not isinstance(a.get("net"), (int, float)):
            salah.append(f"asing[{i}]: net harus angka rupiah penuh (contoh -1070000000000)")
        if not a.get("sumber"):
            salah.append(f"asing[{i}]: sumber (URL berita) wajib diisi")
        if not a.get("kode") or not a.get("tanggal"):
            salah.append(f"asing[{i}]: kode dan tanggal wajib")
    return salah


def _skor_berita(snap: dict, m: dict, waktu: datetime, png: dict) -> tuple[int, str, list, list]:
    """Rata-rata skor berita yang terbit dalam N jam sebelum waktu run."""
    jendela = waktu - timedelta(hours=png["berita_jendela_jam"])
    terbit = {b["id"]: _dt(b.get("published_at")) for b in snap.get("berita", [])}
    nilai: dict = {}   # kunci artikel -> skor
    for b in snap.get("berita", []):
        if b.get("skor") is not None:
            nilai[("id", b["id"])] = (b["skor"], terbit.get(b["id"]))
    baru, skor_rows = [], []
    for b in m.get("skor_berita", []):
        if b.get("artikel_id"):
            k = ("id", b["artikel_id"])
            t = terbit.get(b["artikel_id"])
        else:
            k = ("url", b["url"])
            t = _dt(b.get("published_at"))
            baru.append({"url": b["url"], "judul": b["judul"], "sumber": b.get("sumber") or "pencarian web",
                         "published_at": t.isoformat() if t else None, "ringkasan": b.get("ringkasan"),
                         "kode_terkait": b.get("kode_terkait", [])})
        if t and t > waktu:
            raise MasukanSalah(f"berita terbit setelah waktu analisis: {b.get('url') or b.get('artikel_id')}")
        nilai[k] = (b["skor"], t)
        skor_rows.append({"artikel_id": b.get("artikel_id"), "url": b.get("url"), "target": b.get("target", "IHSG"),
                          "skor": b["skor"], "alasan": b.get("alasan")})
    dipakai = [s for s, t in nilai.values() if t is None or t >= jendela]
    s, ket = aturan.skor_berita(dipakai, tuple(png["berita_ambang"]))
    return s, ket, baru, skor_rows


def _skor_asing(snap: dict, m: dict, png: dict) -> tuple[int, str]:
    hist = {_d(r["tanggal"]): r["net"] for r in snap.get("asing", {}).get("total_reguler", [])}
    for a in m.get("asing", []):
        if a["kode"] == "TOTAL" and a["jenis_pasar"] == "reguler":
            hist[_d(a["tanggal"])] = a["net"]
    rows = [{"tanggal": t, "net": v} for t, v in hist.items()]
    return aturan.skor_asing(rows, png["asing_ambang_net_reguler"], _d(snap["tanggal_acuan"]))


def _kandidat(snap: dict, m: dict) -> list[dict]:
    acuan = _d(snap["tanggal_acuan"])
    batas = acuan - timedelta(days=6)
    top = set(snap.get("asing", {}).get("top_beli_3h", []))
    top |= {a["kode"] for a in m.get("asing", []) if a["kode"] != "TOTAL" and a["net"] > 0
            and batas <= _d(a["tanggal"]) <= acuan}
    batasi = snap.get("kandidat_batas", {}).get("aktif", False)
    hasil = []
    for k in snap.get("kandidat", []):
        k = dict(k)
        kr = [x for x in k["kriteria"] if x != "asing"] + (["asing"] if k["kode"] in top else [])
        k["kriteria"] = kr
        aturan.tetapkan_tier(k, batasi)
        if k["tier"] <= 4:
            hasil.append(k)
    return sorted(hasil, key=lambda x: (x["tier"], -x["poin_kriteria"], x["kode"]))


def _e(x) -> str:
    """Amankan teks bebas untuk format HTML Telegram."""
    return html.escape(str(x), quote=False)


def _ikon(s) -> str:
    return "🟢" if s > 0 else "🔴" if s < 0 else "⚪"


def _blok_html(nama: str, s: int, ket: str) -> list[str]:
    return [f"{_ikon(s)} <b>{nama} {s:+d}</b>" if s else f"{_ikon(s)} <b>{nama} 0</b>", f"     {_e(ket)}"]


def _kalender_html(snap: dict, catatan: str | None) -> str:
    t = snap.get("peristiwa_tinggi_24j", [])
    if catatan:
        return f"📅 <b>Kalender:</b> {'⚠️ ' if t else ''}{_e(catatan)}"
    if not t:
        return "📅 <b>Kalender:</b> tidak ada peristiwa besar 24 jam"
    p = t[0]
    lagi = f" (+{len(t) - 1} lainnya)" if len(t) > 1 else ""
    return (f"📅 <b>Kalender:</b> ⚠️ {_e(p['nama'])}, {tgl_pendek(_d(p['tanggal']))} "
            f"{p.get('waktu_wib') or ''} WIB{lagi}")


def _kandidat_html(k: dict) -> list[str]:
    lbl = f" <i>({_e(k['label'])})</i>" if k.get("label") else ""
    return [f"<b>T{k['tier']} · {k['kode']}</b>{lbl}",
            f"   Masuk {rp(k['masuk_bawah'])}–{rp(k['masuk_atas'])} · SL {rp(k['stop_loss'])}",
            f"   TP1 {rp(k['tp1'])} · TP2 {rp(k['tp2'])} · {k['lot_contoh']} lot",
            f"   Support {rp(k['support'])} ({_e(k['sumber_support'])})"]


def _saringan(snap: dict, m: dict, png: dict) -> list[dict]:
    """Saringan harian: tambah poin asing dari masukan Claude, buang skor di bawah ambang, urutkan, beri peringkat."""
    acuan = _d(snap["tanggal_acuan"])
    batas = acuan - timedelta(days=6)
    top = {a["kode"] for a in m.get("asing", []) if a["kode"] != "TOTAL" and a["net"] > 0
           and batas <= _d(a["tanggal"]) <= acuan}
    s = png["saringan"]
    hasil, pantauan = [], []
    for x in snap.get("saringan", []):
        x = dict(x)
        if x["kode"] in top and not x.get("asing"):
            x["asing"] = True
            x["skor"] += 1
            x["alasan"] = "; ".join(filter(None, [x.get("alasan"), "masuk top beli asing"]))
        if x["skor"] >= s["skor_min"]:
            hasil.append(x)
        elif x["skor"] == s["skor_min"] - 1:
            pantauan.append(x["kode"])
    snap["_saringan_pantauan"] = sorted(pantauan)
    # 1.3: rebound (rencana beli pagi) diurutkan menurut skor; breakout/momentum (tidak dikejar pagi)
    # diurutkan menurut RSI. Uji setahun: di antara breakout, skor 4 tidak lebih baik dari skor 3,
    # sedangkan RSI tinggi berkaitan dengan kenaikan esok hari yang lebih besar.
    reb = aturan.urutkan_saringan([x for x in hasil if _rebound(x)])
    brk = sorted([x for x in hasil if not _rebound(x)], key=lambda x: (-(x.get("rsi14") or 0), -x["vol_x"], x["kode"]))
    hasil = reb + brk
    if s.get("maks_tampil"):
        hasil = hasil[:s["maks_tampil"]]
    # 1.4: Top Buy = rebound teratas (skor, lalu volume). Uji setahun: per hari hasilnya setara dengan
    # membeli semua rebound (tidak lebih buruk), jadi dipakai sebagai pilihan fokus dan dicatat terpisah.
    if reb and hasil and _rebound(hasil[0]):
        hasil[0]["top_buy"] = True
    for i, x in enumerate(hasil, 1):
        x["peringkat"] = i       # urutan simpan; tidak ditampilkan sebagai peringkat peluang
    return hasil


def _rebound(x: dict) -> bool:
    return "rebound" in (x.get("setup") or [])


def _saringan_html(daftar: list[dict], judul: str, info: dict) -> list[str]:
    t = ["", GARIS, f"🔎 <b>{judul}</b> · {len(daftar)} saham"]
    if info.get("saham_likuid_dinilai"):
        kondisi = {True: "IHSG di atas MA20", False: "IHSG di bawah MA20", None: "MA20 IHSG belum ada"}
        t.append(f"<i>Dari {info['saham_likuid_dinilai']} saham likuid · {kondisi[info.get('ihsg_atas_ma20')]}</i>")
    pantau = info.get("pantauan") or []
    baris_pantau = [f"<i>Pantauan (skor di bawah ambang, belum layak masuk): {', '.join(pantau)}</i>"] if pantau else []
    if not daftar:
        t.append("Tidak ada saham yang lolos saringan.")
        return t + baris_pantau
    top = [x for x in daftar if x.get("top_buy")]
    reb = [x for x in daftar if _rebound(x) and not x.get("top_buy")]
    brk = [x for x in daftar if not _rebound(x)]
    if top:
        x = top[0]
        t += ["", f"⭐ <b>TOP BUY: {x['kode']}</b> · Rebound ★{x['skor']}",
              f"   {rp(x['harga_acuan'])} ({pct(x['chg_pct'], 1)}) · vol {rp(x['vol_x'], 1)}x",
              f"   Masuk {rp(x['masuk_bawah'])}–{rp(x['masuk_atas'])} · SL {rp(x['stop_loss'])}",
              *([f"   Buka ≤{rp(x['buka_masuk'])} masuk awal · ≥{rp(x['buka_lewati'])} lewati"]
                if x.get("buka_masuk") else []),
              f"   TP1 {rp(x['tp1'])} · TP2 {rp(x['tp2'])} · "
              + (f"{x['lot_contoh']} lot" if x["lot_contoh"] else "modal contoh < 1 lot")]
        if x.get("alasan"):
            t.append(f"   <i>{_e(x['alasan'])}</i>")
        t.append("   <i>Rebound dengan skor tertinggi. Belum terbukti lebih unggul dari rebound lain; "
                 "hasilnya dicatat terpisah di rekap sore.</i>")
    else:
        t += ["", "⭐ <b>TOP BUY:</b> tidak ada hari ini (tidak ada rebound yang lolos; breakout tidak dikejar pagi)."]
    if reb:
        t += ["", f"🟢 <b>Rebound lain — rencana beli pagi</b> · {len(reb)}" if top else
              f"🟢 <b>Rebound — rencana beli pagi</b> · {len(reb)}",
              "<i>Dibuka turun = masuk awal · dibuka naik = lewati · datar = tunggu laporan 09.15.</i>"]
        for x in reb:
            t += ["", f"<b>{x['kode']}</b> · ★{x['skor']} · {rp(x['harga_acuan'])} ({pct(x['chg_pct'], 1)}) · "
                      f"vol {rp(x['vol_x'], 1)}x",
                  f"   Masuk {rp(x['masuk_bawah'])}–{rp(x['masuk_atas'])} · SL {rp(x['stop_loss'])}",
                  *([f"   Buka ≤{rp(x['buka_masuk'])} masuk awal · ≥{rp(x['buka_lewati'])} lewati"]
                    if x.get("buka_masuk") else []),
                  f"   TP1 {rp(x['tp1'])} · TP2 {rp(x['tp2'])} · "
                  + (f"{x['lot_contoh']} lot" if x["lot_contoh"] else "modal contoh < 1 lot")]
            if x.get("alasan"):
                t.append(f"   <i>{_e(x['alasan'])}</i>")
    if brk:
        t += ["", f"🚀 <b>Breakout / momentum — jangan dikejar pagi</b> · {len(brk)}",
              "<i>Kenaikan lanjutan biasanya sudah terjadi saat pembukaan. Sudah memegang: dibuka naik = "
              "momen ambil untung. Belum memegang: tidak disarankan beli pagi.</i>"]
        for x in brk:
            setup = "+".join(aturan.SETUP_NAMA[s] for s in x["setup"])
            t += ["", f"<b>{x['kode']}</b> · {setup} · RSI {rp(x.get('rsi14') or 0, 0)} · "
                      f"{rp(x['harga_acuan'])} ({pct(x['chg_pct'], 1)}) · vol {rp(x['vol_x'], 1)}x",
                  f"   Bagi yang memegang: SL {rp(x['stop_loss'])} · TP1 {rp(x['tp1'])} · TP2 {rp(x['tp2'])}"]
            if x.get("alasan"):
                t.append(f"   <i>{_e(x['alasan'])}</i>")
    return t + ([""] + baris_pantau if baris_pantau else [])


def _jeda_html(snap: dict) -> list[str]:
    j = snap.get("jeda_sl") or {}
    if not j:
        return []
    isi = ", ".join(f"{k} ({v})" for k, v in j.items())
    return ["", f"<i>Dijeda setelah kena SL: {_e(isi)}</i>"]


def _rekap_html(snap: dict) -> list[str]:
    r = snap.get("rekap") or {}
    if not r.get("jenis"):
        return []
    t = ["", GARIS, f"📋 <b>Rekap rekomendasi</b> ({tgl_pendek(_d(r['mulai']))}–{tgl_pendek(_d(r['sampai']))})"]
    for jenis, x in r["jenis"].items():
        tp2 = f" ({x['tp2']} TP2)" if x.get("tp2") else ""
        t.append(f"• <b>{_e(jenis)}</b>: {x['dikirim']} dikirim")
        bag = [f"✅ {x['target']} target{tp2}", f"🛑 {x['sl']} SL"]
        if x.get("waktu"):
            bag.append(f"⌛ {x['waktu']} habis waktu")
        bag.append(f"⏳ {x['berjalan']} berjalan")
        if x.get("tidak_masuk"):
            bag.append(f"⛔ {x['tidak_masuk']} tak masuk zona")
        t.append("   " + " · ".join(bag))
        rata = []
        if x.get("rata_selesai_pct") is not None:
            rata.append(f"rata selesai {pct(x['rata_selesai_pct'], 1)}")
        if x.get("rata_berjalan_pct") is not None:
            rata.append(f"rata berjalan {pct(x['rata_berjalan_pct'], 1)}")
        if rata:
            t.append("   " + " · ".join(rata))
    return t


def _status_intraday(k: dict, i: dict) -> str:
    if i["low"] <= float(k["stop_loss"]):
        return "🛑 SL tersentuh"
    if i["high"] >= float(k["tp1"]) and i["low"] <= float(k["masuk_atas"]):
        return "🎯 zona & TP1 tersentuh"
    if i["low"] <= float(k["masuk_atas"]):
        return "✅ zona tersentuh, aman dari SL"
    return "⏳ zona belum tersentuh"


def _arah_kata(p: float) -> str:
    return "📈 condong naik" if p >= 0.55 else "📉 condong turun" if p <= 0.45 else "⚖️ netral"


def susun(snap: dict, m: dict, waktu: datetime | None = None) -> dict:
    png = pengaturan()
    waktu = waktu or sekarang()
    salah = periksa_masukan(m, snap)
    if salah:
        raise MasukanSalah("; ".join(salah))
    if not snap.get("hari_bursa"):
        raise MasukanSalah(f"{snap['tanggal']} bukan hari bursa ({snap.get('libur')}); tidak ada laporan.")
    if "ihsg" not in snap:
        raise MasukanSalah("snapshot tidak memuat data IHSG; " + "; ".join(snap.get("peringatan", [])))

    sesi = snap["sesi"]
    cat = m.get("catatan", {}) or {}
    ih = snap["ihsg"]
    oto = snap["skor_otomatis"]
    sb, kb, artikel_baru, skor_rows = _skor_berita(snap, m, waktu, png)
    sa, ka = _skor_asing(snap, m, png)
    skor = {"global": oto["global"]["skor"], "asing": sa, "teknikal": oto["teknikal"]["skor"], "berita": sb}
    ket = {"global": oto["global"]["keterangan"], "asing": ka, "teknikal": oto["teknikal"]["keterangan"],
           "berita": kb}
    tinggi = bool(snap.get("peristiwa_tinggi_24j"))

    lap: dict = {
        "versi_format": 1, "tanggal": snap["tanggal"], "sesi": sesi, "waktu_run": waktu.isoformat(),
        "versi_aturan": png["versi_aturan"], "versi_instruksi": png["versi_instruksi"],
        "data_asof": snap["dibuat_at"], "skor_blok": [], "prediksi": [], "kandidat": [],
        "skor_berita": skor_rows, "artikel_baru": artikel_baru, "asing": m.get("asing", []),
        "peristiwa_emiten": m.get("peristiwa_emiten", []), "status_emiten": m.get("status_emiten", []),
        "peristiwa_baru": m.get("peristiwa_baru", []), "catatan": cat, "saringan": [],
    }
    for b in BLOK:
        lap["skor_blok"].append({"blok": b, "target": "IHSG", "skor": skor[b], "keterangan": ket[b]})
    lap["skor_blok"].append({"blok": "kalender", "target": "IHSG", "skor": None,
                             "keterangan": "; ".join(p["nama"] for p in snap.get("peristiwa_tinggi_24j", [])) or None})

    pr = None
    if sesi in ("pagi", "sore"):
        pr = aturan.prediksi(skor, png["bobot"], png, ih["close"], ih["atr14"], tinggi)
        pr.update({"target": "IHSG", "horizon": "penutupan_hari_ini" if sesi == "pagi" else "penutupan_besok",
                   "tanggal_target": snap["tanggal_target"]})
        lap["prediksi"].append(pr)
        lap["skor_blok"].append({"blok": "gabungan", "target": "IHSG", "skor": pr["gabungan"], "keterangan": None})
    if sesi == "pagi":
        lap["kandidat"] = _kandidat(snap, m)
    if sesi in ("pagi", "sore"):
        lap["saringan"] = _saringan(snap, m, png)
        lap["saringan_pantauan"] = snap.pop("_saringan_pantauan", [])

    lap["teks"] = teks_laporan(snap, lap, skor, ket, pr, cat)
    return lap


def _support_ihsg(ih: dict) -> str:
    lv = [rp(s["level"]) for s in ih.get("support", [])[:2]]
    return " / ".join(lv) if lv else "-"


IKON_SESI = {"pagi": "🌅", "siang": "🕛", "sore": "🌇"}
GARIS = "━━━━━━━━━━━━━━"


def teks_laporan(snap, lap, skor, ket, pr, cat) -> str:
    """Teks laporan untuk Telegram (format HTML: <b>, <i>). Baris dibuat pendek agar rapi di layar HP."""
    sesi = snap["sesi"]
    hari = _d(snap["tanggal"])
    ih = snap["ihsg"]
    jam = datetime.fromisoformat(lap["waktu_run"]).astimezone(WIB).strftime("%H.%M")
    t = [f"{IKON_SESI[sesi]} <b>IHSG {JUDUL[sesi]}</b>", f"{tgl_panjang(hari)} · {jam} WIB"]
    for p in snap.get("peringatan", []):
        t.append(f"⚠️ {_e(p)}")
    t.append("")

    # ───────────── SIANG ─────────────
    if sesi == "siang":
        intr = snap.get("intraday", {}).get("^JKSE")
        if intr:
            chg = (intr["harga"] / ih["close"] - 1) * 100
            t.append(f"<b>Sesi I:</b> {rp(intr['harga'], 2)} ({pct(chg)})")
            t.append(f"<b>Gerak sesi I:</b> {rp(intr['low'], 0)} – {rp(intr['high'], 0)}")
        else:
            t.append("<b>Sesi I:</b> data intraday tidak tersedia")
        for p in snap.get("prediksi_pagi", []):
            t.append(f"<b>Prediksi pagi:</b> naik {round(float(p['peluang_naik']) * 100)}%, "
                     f"rentang {rp(p['rentang_bawah'], 0)}–{rp(p['rentang_atas'], 0)}")
            if intr:
                di = float(p["rentang_bawah"]) <= intr["harga"] <= float(p["rentang_atas"])
                t.append("     ✅ masih di dalam rentang" if di else "     ❌ keluar dari rentang")
        if cat.get("asing_sesi1"):
            t += ["", "🌏 <b>Asing sesi I</b>", _e(cat["asing_sesi1"])]
        if cat.get("sesi2"):
            t += ["", "🔭 <b>Sesi II</b>", _e(cat["sesi2"])]
        kd = snap.get("kandidat_hari_ini", [])
        if kd:
            t += ["", "🎯 <b>Kandidat pagi</b>"]
            for k in kd:
                i = snap.get("intraday", {}).get(f"{k['kode']}.JK")
                if not i:
                    t.append(f"• {k['kode']}: data intraday tidak ada")
                    continue
                t.append(f"• <b>{k['kode']}</b> {rp(i['harga'])} — {_status_intraday(k, i)}")
        sr = snap.get("saringan_hari_ini", [])
        if sr:
            t += ["", f"🔎 <b>Saringan pagi</b> · {len(sr)} saham"]
            for k in sr:
                i = snap.get("intraday", {}).get(f"{k['kode']}.JK")
                if not i:
                    t.append(f"• {k['kode']}: data intraday tidak ada")
                    continue
                chg = (i["harga"] / float(k["harga_acuan"]) - 1) * 100
                t.append(f"• <b>{k['kode']}</b> {rp(i['harga'])} ({pct(chg, 1)}) — {_status_intraday(k, i)}")
        if cat.get("penutup"):
            t += ["", f"💬 <i>{_e(cat['penutup'])}</i>"]
        return "\n".join(t)

    # ───────────── SORE: hasil hari ini ─────────────
    if sesi == "sore":
        t.append(f"<b>Tutup:</b> {rp(ih['close'], 2)} ({pct(ih['chg_pct'])})")
        for p in snap.get("prediksi_pagi", []):
            if p.get("harga_aktual") is None:
                t.append("<b>Prediksi pagi:</b> belum bisa dinilai")
                continue
            arah = {True: "✅ BENAR", False: "❌ SALAH", None: "⚖️ netral (tidak dinilai)"}[p.get("arah_benar")]
            t.append(f"<b>Prediksi pagi:</b> naik {round(float(p['peluang_naik']) * 100)}% → {arah}")
            t.append(f"     Dalam rentang: {'✅ ya' if p.get('dalam_rentang') else '❌ tidak'} · "
                     f"Brier {rp(float(p['skor_brier']), 2)}")
        reg = [a for a in lap["asing"] if a["kode"] == "TOTAL" and _d(a["tanggal"]) == hari]
        beli = [a["kode"] for a in sorted(lap["asing"], key=lambda a: -a["net"])
                if a["kode"] != "TOTAL" and a["net"] > 0 and _d(a["tanggal"]) == hari][:5]
        jual = [a["kode"] for a in sorted(lap["asing"], key=lambda a: a["net"])
                if a["kode"] != "TOTAL" and a["net"] < 0 and _d(a["tanggal"]) == hari][:5]
        if reg or beli or jual:
            t += ["", "🌏 <b>Asing hari ini</b>"]
            for a in reg:
                t.append(f"• {a['jenis_pasar'].capitalize()}: {rp_singkat(a['net'])}")
            if beli:
                t.append(f"• Top beli: {', '.join(beli)}")
            if jual:
                t.append(f"• Top jual: {', '.join(jual)}")
        t += ["", GARIS, f"🔮 <b>Untuk {tgl_panjang(_d(snap['tanggal_target']))}</b>", ""]
    else:
        t.append(f"<b>Acuan:</b> {rp(ih['close'], 2)} ({tgl_pendek(_d(ih['tanggal']))}, {pct(ih['chg_pct'])})")

    # ───────────── ringkasan prediksi (pagi & sore) ─────────────
    peluang = round(pr["peluang_naik"] * 100)
    t.append(f"<b>Peluang naik:</b> {peluang}% {_arah_kata(pr['peluang_naik'])}")
    t.append(f"<b>Rentang:</b> {rp(pr['rentang_bawah'], 0)} – {rp(pr['rentang_atas'], 0)}")
    t.append(f"<b>Support:</b> {_support_ihsg(ih)}")
    if pr["volatilitas_tinggi"]:
        t.append("⚠️ <b>VOLATILITAS TINGGI</b>: peluang ditarik ke 50%, rentang diperlebar")
    if cat.get("penutup"):
        t += ["", f"💬 <i>{_e(cat['penutup'])}</i>"]

    nama = {"global": "Global", "asing": "Asing", "teknikal": "Teknikal", "berita": "Berita"}
    t += ["", f"📊 <b>Skor per blok</b> (gabungan {rp(pr['gabungan'], 2)})"]
    for b in BLOK:
        t += _blok_html(nama[b], skor[b], cat.get(b) or ket[b])
    t.append(_kalender_html(snap, cat.get("kalender")))

    if cat.get("portofolio"):
        t += ["", "💼 <b>Portofolio</b>", _e(cat["portofolio"])]

    if sesi == "sore":
        ev = snap.get("evaluasi", {}).get("prediksi", {})
        baris = []
        for hz, e in ev.items():
            if e.get("ketepatan") is None:
                continue
            nama_hz = "Pagi" if hz == "penutupan_hari_ini" else "Sore"
            if e["n_berarah"] < 20:
                baris.append(f"• {nama_hz}: {e['benar']}/{e['n_berarah']} benar (perlu ≥20 hari)")
            else:
                baris.append(f"• {nama_hz}: {e['benar']}/{e['n_berarah']} = {round(e['ketepatan'] * 100)}% "
                             f"±{round(e['margin_error'] * 100)}% (selalu naik: "
                             f"{round(e['pembanding']['selalu_naik'] * 100)}%)")
        if baris:
            t += ["", "📈 <b>Ketepatan sejauh ini</b>"] + baris

    if sesi == "pagi":
        tampil = [k for k in lap["kandidat"] if k["tier"] <= 3]
        t += ["", GARIS, "🎯 <b>Kandidat rebound LQ45</b>"]
        if snap.get("kandidat_batas", {}).get("aktif"):
            t.append(f"<i>Dibatasi: {_e(', '.join(snap['kandidat_batas']['alasan']))}</i>")
        png = pengaturan()
        maks = png.get("kandidat_maks_tampil") or len(tampil)
        if not tampil:
            t.append("Tidak ada kandidat Tier 1–3 hari ini.")
        for k in tampil[:maks]:
            t += [""] + _kandidat_html(k)
        if len(tampil) > maks:
            t += ["", f"<i>+{len(tampil) - maks} kandidat lain tercatat</i>"]
        t += _saringan_html(lap["saringan"], "Saringan hari ini",
                            {**snap.get("saringan_info", {}), "pantauan": lap.get("saringan_pantauan")})
        t += _jeda_html(snap)
        t += ["", f"<i>Lot contoh: modal {rp_singkat(png['modal_contoh'])}, risiko "
                  f"{round(png['risiko_per_posisi'] * 100)}%. Bukan sinyal beli.</i>"]
    if sesi == "sore":
        t += _rekap_html(snap)
        lap["rekap"] = snap.get("rekap")
        t += _saringan_html(lap["saringan"], f"Saringan untuk {tgl_pendek(_d(snap['tanggal_target']))}",
                            {**snap.get("saringan_info", {}), "pantauan": lap.get("saringan_pantauan")})
        t += _jeda_html(snap)
        t += ["", "<i>Daftar final dikirim di laporan pagi (bisa berubah karena data asing dan berita).</i>"]
    return "\n".join(t)


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("masukan")
    ap.add_argument("--snapshot", default=str(AKAR / "snapshot" / "terbaru.json"))
    ap.add_argument("--waktu", help="ISO datetime (uji); default sekarang")
    a = ap.parse_args()
    snap = json.loads(open(a.snapshot, encoding="utf-8").read())
    m = json.loads(open(a.masukan, encoding="utf-8").read())
    try:
        lap = susun(snap, m, _dt(a.waktu) if a.waktu else None)
    except MasukanSalah as e:
        sys.exit(f"MASUKAN DITOLAK: {e}")
    keluar = AKAR / "laporan" / f"{lap['tanggal']}-{lap['sesi']}.json"
    keluar.parent.mkdir(exist_ok=True)
    keluar.write_text(json.dumps(lap, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(lap["teks"])
    print(f"\n-> {keluar.relative_to(AKAR)}")


if __name__ == "__main__":
    utama()
