"""Gabungkan snapshot + masukan Claude menjadi file laporan (laporan/YYYY-MM-DD-sesi.json).

    python -m ihsg.susun_laporan masukan/2026-11-10-pagi.json

Claude hanya memberi penilaian (skor berita, angka asing dari berita, catatan).
Semua perhitungan skor, peluang, rentang, dan tier dilakukan di sini dengan aturan yang sama
setiap kali, lalu teks laporan untuk Telegram disusun otomatis.
"""
from __future__ import annotations

import argparse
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


def _baris_blok(nama: str, s: int, ket: str) -> str:
    return f"{nama:<9}{s:+d}  {ket}" if s else f"{nama:<9} 0  {ket}"


def _baris_kalender(snap: dict, catatan: str | None) -> str:
    t = snap.get("peristiwa_tinggi_24j", [])
    if catatan:
        return f"Kalender  {'!' if t else '-'}  {catatan}"
    if not t:
        return "Kalender  -  tidak ada peristiwa berdampak tinggi 24 jam"
    p = t[0]
    lagi = f" (+{len(t) - 1} lainnya)" if len(t) > 1 else ""
    return f"Kalender  !  {p['nama']} {tgl_pendek(_d(p['tanggal']))} {p.get('waktu_wib') or ''}{lagi}".rstrip()


def _baris_kandidat(k: dict) -> list[str]:
    lbl = f" [{k['label']}]" if k.get("label") else ""
    return [f"T{k['tier']} {k['kode']} | Masuk {rp(k['masuk_bawah'])}-{rp(k['masuk_atas'])} | "
            f"Support {rp(k['support'])} ({k['sumber_support']}){lbl}",
            f"   SL {rp(k['stop_loss'])} | TP1 {rp(k['tp1'])} | TP2 {rp(k['tp2'])} | {k['lot_contoh']} lot"]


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
        "peristiwa_baru": m.get("peristiwa_baru", []), "catatan": cat,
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

    lap["teks"] = teks_laporan(snap, lap, skor, ket, pr, cat)
    return lap


def _support_ihsg(ih: dict) -> str:
    lv = [rp(s["level"]) for s in ih.get("support", [])[:2]]
    return " / ".join(lv) if lv else "-"


def teks_laporan(snap, lap, skor, ket, pr, cat) -> str:
    sesi = snap["sesi"]
    hari = _d(snap["tanggal"])
    ih = snap["ihsg"]
    jam = datetime.fromisoformat(lap["waktu_run"]).astimezone(WIB).strftime("%H.%M")
    t = [f"IHSG {JUDUL[sesi]} — {tgl_panjang(hari)} ({jam})"]
    for p in snap.get("peringatan", []):
        t.append(f"⚠ {p}")

    if sesi == "siang":
        intr = snap.get("intraday", {}).get("^JKSE")
        if intr:
            chg = (intr["harga"] / ih["close"] - 1) * 100
            t.append(f"Sesi I: {rp(intr['harga'], 2)} ({pct(chg)}) | rentang {rp(intr['low'], 0)}-{rp(intr['high'], 0)}")
        else:
            t.append("Sesi I: data intraday tidak tersedia")
        for p in snap.get("prediksi_pagi", []):
            posisi = ""
            if intr:
                posisi = " -> di dalam rentang" if float(p["rentang_bawah"]) <= intr["harga"] <= float(p["rentang_atas"]) \
                    else " -> di luar rentang"
            t.append(f"Prediksi pagi: peluang naik {round(float(p['peluang_naik']) * 100)}%, "
                     f"rentang {rp(p['rentang_bawah'], 0)}-{rp(p['rentang_atas'], 0)}{posisi}")
        if cat.get("asing_sesi1"):
            t.append(f"Asing sesi I: {cat['asing_sesi1']}")
        if cat.get("sesi2"):
            t.append(f"Sesi II: {cat['sesi2']}")
        kd = snap.get("kandidat_hari_ini", [])
        if kd:
            t.append("")
            t.append("Kandidat pagi:")
            for k in kd[:5]:
                i = snap.get("intraday", {}).get(f"{k['kode']}.JK")
                if not i:
                    t.append(f"{k['kode']}: data intraday tidak ada")
                    continue
                if i["low"] <= float(k["stop_loss"]):
                    st = "SL tersentuh"
                elif i["high"] >= float(k["tp1"]) and i["low"] <= float(k["masuk_atas"]):
                    st = "zona & TP1 tersentuh"
                elif i["low"] <= float(k["masuk_atas"]):
                    st = "zona tersentuh, belum kena SL"
                else:
                    st = "zona belum tersentuh"
                t.append(f"{k['kode']} {rp(i['harga'])}: {st} (low {rp(i['low'])})")
        if cat.get("penutup"):
            t += ["", cat["penutup"]]
        return "\n".join(t)

    if sesi == "sore":
        t.append(f"Tutup: {rp(ih['close'], 2)} ({pct(ih['chg_pct'])})")
        for p in snap.get("prediksi_pagi", []):
            if p.get("harga_aktual") is None:
                t.append("Prediksi pagi: belum bisa dinilai (data penutupan belum masuk)")
                continue
            arah = {True: "BENAR", False: "SALAH", None: "netral"}[p.get("arah_benar")]
            t.append(f"Prediksi pagi: naik {round(float(p['peluang_naik']) * 100)}% -> {arah} | "
                     f"dalam rentang: {'ya' if p.get('dalam_rentang') else 'tidak'} | Brier {rp(float(p['skor_brier']), 2)}")
        reg = [a for a in lap["asing"] if a["kode"] == "TOTAL" and _d(a["tanggal"]) == hari]
        if reg:
            bag = [f"{a['jenis_pasar']} {rp_singkat(a['net'])}" for a in reg]
            t.append(f"Asing hari ini: {' | '.join(bag)}")
        beli = [a["kode"] for a in sorted(lap["asing"], key=lambda a: -a["net"])
                if a["kode"] != "TOTAL" and a["net"] > 0 and _d(a["tanggal"]) == hari][:5]
        if beli:
            t.append(f"Top beli asing: {', '.join(beli)}")
        t.append("")
        t.append(f"Untuk {tgl_panjang(_d(snap['tanggal_target']))}:")
    else:
        t.append(f"Acuan: {rp(ih['close'], 2)} ({tgl_pendek(_d(ih['tanggal']))} {pct(ih['chg_pct'])})")
        t.append("")

    nama = {"global": "Global", "asing": "Asing", "teknikal": "Teknikal", "berita": "Berita"}
    for b in BLOK:
        t.append(_baris_blok(nama[b], skor[b], cat.get(b) or ket[b]))
    t.append(_baris_kalender(snap, cat.get("kalender")))
    t.append("")
    tarik = " (ditarik ke 50% karena peristiwa)" if pr["volatilitas_tinggi"] else ""
    kata = "ditutup naik" if sesi == "pagi" else "naik besok"
    t.append(f"Gabungan: {rp(pr['gabungan'], 2)} -> peluang {kata} {round(pr['peluang_naik'] * 100)}%{tarik}")
    vol = " | VOLATILITAS TINGGI" if pr["volatilitas_tinggi"] else ""
    t.append(f"Rentang: {rp(pr['rentang_bawah'], 0)}-{rp(pr['rentang_atas'], 0)} | Support {_support_ihsg(ih)}{vol}")
    if cat.get("penutup"):
        t.append(cat["penutup"])
    if cat.get("portofolio"):
        t += ["", f"Portofolio: {cat['portofolio']}"]

    if sesi == "sore":
        ev = snap.get("evaluasi", {}).get("prediksi", {})
        for hz, e in ev.items():
            if e.get("ketepatan") is None:
                continue
            nama_hz = "prediksi pagi" if hz == "penutupan_hari_ini" else "prediksi sore"
            if e["n_berarah"] < 20:
                t.append(f"Ketepatan {nama_hz}: {e['benar']}/{e['n_berarah']} (belum bermakna, perlu ≥20 hari)")
            else:
                t.append(f"Ketepatan {nama_hz}: {e['benar']}/{e['n_berarah']} "
                         f"({round(e['ketepatan'] * 100)}% ±{round(e['margin_error'] * 100)}%) "
                         f"| pembanding selalu naik {round(e['pembanding']['selalu_naik'] * 100)}%")

    if sesi == "pagi":
        tampil = [k for k in lap["kandidat"] if k["tier"] <= 3]
        t.append("")
        if snap.get("kandidat_batas", {}).get("aktif"):
            t.append(f"REBOUND (dibatasi: {', '.join(snap['kandidat_batas']['alasan'])})")
        else:
            t.append("REBOUND — bukan sinyal beli, masih diuji")
        if not tampil:
            t.append("Tidak ada kandidat Tier 1–3 hari ini.")
        for k in tampil[:3]:
            t += _baris_kandidat(k)
        if len(tampil) > 3:
            t.append(f"(+{len(tampil) - 3} kandidat Tier 1–3 lain tercatat)")
        png = pengaturan()
        t.append(f"Lot contoh: modal {rp_singkat(png['modal_contoh'])}, risiko {round(png['risiko_per_posisi'] * 100)}%")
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
