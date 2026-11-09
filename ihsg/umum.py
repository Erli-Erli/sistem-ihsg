"""Fungsi bersama: lokasi file, pengaturan, zona waktu, hari bursa, fraksi harga."""
from __future__ import annotations

import csv
import json
import math
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

AKAR = Path(__file__).resolve().parent.parent
CONFIG = AKAR / "config"
WIB = timezone(timedelta(hours=7))


def pengaturan() -> dict:
    return json.loads((CONFIG / "pengaturan.json").read_text(encoding="utf-8"))


def baca_csv(nama: str) -> list[dict]:
    with open(CONFIG / nama, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sekarang() -> datetime:
    return datetime.now(WIB)


def hari_ini() -> date:
    return sekarang().date()


def libur_dari_csv() -> set[date]:
    return {date.fromisoformat(r["tanggal"]) for r in baca_csv("libur.csv")}


def hari_bursa(d: date, libur: set[date] | None = None) -> bool:
    libur = libur_dari_csv() if libur is None else libur
    return d.weekday() < 5 and d not in libur


def hari_bursa_berikut(d: date, libur: set[date] | None = None) -> date:
    libur = libur_dari_csv() if libur is None else libur
    n = d + timedelta(days=1)
    while not hari_bursa(n, libur):
        n += timedelta(days=1)
    return n


def hari_bursa_sebelum(d: date, libur: set[date] | None = None) -> date:
    libur = libur_dari_csv() if libur is None else libur
    n = d - timedelta(days=1)
    while not hari_bursa(n, libur):
        n -= timedelta(days=1)
    return n


# ── Jendela waktu per sesi (WIB) ──
# Jadwal GitHub bisa terlambat berjam-jam. Snapshot dari jadwal otomatis hanya dibuat
# di dalam jendela ini; jalankan manual (workflow_dispatch) selalu diizinkan.
JENDELA = {"pagi": ("06:00", "10:30"), "siang": ("11:30", "14:30"), "sore": ("15:45", "20:00")}


def dalam_jendela(sesi: str, waktu: datetime | None = None) -> bool:
    w = (waktu or sekarang()).strftime("%H:%M")
    a, b = JENDELA[sesi]
    return a <= w <= b


def dari_jadwal_otomatis() -> bool:
    import os
    return os.environ.get("GITHUB_EVENT_NAME") == "schedule"


# ── Fraksi harga BEI ──
def fraksi(harga: float) -> int:
    if harga < 200:
        return 1
    if harga < 500:
        return 2
    if harga < 2000:
        return 5
    if harga < 5000:
        return 10
    return 25


def bulat_bawah(harga: float) -> float:
    t = fraksi(harga)
    return math.floor(harga / t + 1e-9) * t


def bulat_atas(harga: float) -> float:
    t = fraksi(harga)
    return math.ceil(harga / t - 1e-9) * t


def rp(x: float | None, desimal: int = 0) -> str:
    """Format angka gaya Indonesia: 5050.43 -> '5.050,43'."""
    if x is None:
        return "-"
    s = f"{x:,.{desimal}f}"
    return s.replace(",", "#").replace(".", ",").replace("#", ".")


def rp_singkat(x: float | None) -> str:
    """Nilai rupiah ringkas: -1.07e12 -> '-Rp1,07 T', 5.16e11 -> 'Rp516 M'."""
    if x is None:
        return "-"
    tanda = "-" if x < 0 else ""
    a = abs(x)
    if a >= 1e12:
        return f"{tanda}Rp{rp(a / 1e12, 2)} T"
    if a >= 1e9:
        return f"{tanda}Rp{rp(a / 1e9, 0)} M"
    return f"{tanda}Rp{rp(a / 1e6, 0)} jt"


def pct(x: float | None, desimal: int = 2, tanda: bool = True) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "-"
    s = rp(x, desimal)
    return ("+" + s if x > 0 and tanda else s) + "%"


NAMA_HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
NAMA_BULAN = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def tgl_pendek(d: date) -> str:
    return f"{d.day} {NAMA_BULAN[d.month]}"


def tgl_panjang(d: date) -> str:
    return f"{NAMA_HARI[d.weekday()]}, {d.day} {NAMA_BULAN[d.month]} {d.year}"
