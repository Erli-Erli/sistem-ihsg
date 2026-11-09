"""Ambil judul berita dari RSS media pasar modal (config/rss.csv) ke berita.artikel.

    python -m ihsg.ambil_berita

Waktu terbit asli disimpan apa adanya (published_at) agar evaluasi tidak memakai
berita yang belum terbit saat prediksi dibuat.
"""
from __future__ import annotations

import html
import re
import urllib.request
from datetime import datetime, timezone

import feedparser

from .db import sambung
from .umum import baca_csv

_AGEN = "Mozilla/5.0 (sistem-ihsg; pembaca RSS)"
_TAG = re.compile(r"<[^>]+>")


def _bersih(s: str | None, maks: int = 600) -> str:
    s = html.unescape(_TAG.sub(" ", s or ""))
    return re.sub(r"\s+", " ", s).strip()[:maks]


def _waktu(e) -> datetime | None:
    for k in ("published_parsed", "updated_parsed"):
        t = e.get(k)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def kode_dalam(teks: str, semesta: set[str]) -> list[str]:
    ditemukan = set(re.findall(r"\b[A-Z]{4}\b", teks)) & semesta
    if re.search(r"\bIHSG\b", teks):
        ditemukan.add("IHSG")
    return sorted(ditemukan)


def ambil_feed(url: str) -> list:
    req = urllib.request.Request(url, headers={"User-Agent": _AGEN})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read()
    return feedparser.parse(data).entries


def utama() -> None:
    with sambung("etl") as kon, kon.cursor() as c:
        c.execute("SELECT kode FROM master.emiten")
        semesta = {r["kode"] for r in c.fetchall()}
        total = 0
        for s in baca_csv("rss.csv"):
            try:
                entri = ambil_feed(s["url"])
            except Exception as e:
                print(f"{s['nama']}: GAGAL ({e.__class__.__name__}: {e})")
                continue
            baru = 0
            for e in entri:
                url = e.get("link")
                judul = _bersih(e.get("title"), 300)
                if not url or not judul:
                    continue
                ringkas = _bersih(e.get("summary"))
                c.execute(
                    """INSERT INTO berita.artikel (url, judul, sumber, published_at, ringkasan, kode_terkait)
                       VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (url) DO NOTHING""",
                    (url, judul, s["nama"], _waktu(e), ringkas, kode_dalam(judul + " " + ringkas, semesta)),
                )
                baru += c.rowcount
            kon.commit()
            total += baru
            print(f"{s['nama']}: {len(entri)} entri, {baru} baru")
        print(f"berita baru total: {total}")


if __name__ == "__main__":
    utama()
