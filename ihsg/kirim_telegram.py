"""Kirim laporan yang belum terkirim ke Telegram, lalu catat statusnya.

    python -m ihsg.kirim_telegram          # kirim semua yang menunggu
    python -m ihsg.kirim_telegram --uji    # kirim satu pesan uji

Token dan ID chat dibaca dari TELEGRAM_BOT_TOKEN dan TELEGRAM_CHAT_ID (GitHub Secrets).
Token tidak pernah dicetak ke log.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from .db import sambung

BATAS = 4000  # batas Telegram 4096 karakter per pesan


def _rahasia() -> tuple[str, str]:
    """Ambil token dan ID chat. Spasi, baris baru, atau teks lain yang ikut tersalin diabaikan."""
    mentah_tok = os.environ.get("TELEGRAM_BOT_TOKEN") or ""
    mentah_chat = os.environ.get("TELEGRAM_CHAT_ID") or ""
    m = re.search(r"\d{6,}:[A-Za-z0-9_-]{30,}", mentah_tok)
    c = re.search(r"-?\d{5,}", mentah_chat)
    if not m:
        sys.exit("TELEGRAM_BOT_TOKEN kosong atau bentuknya bukan token bot (angka:huruf-acak).")
    if not c:
        sys.exit("TELEGRAM_CHAT_ID kosong atau bukan angka.")
    tok, chat = m.group(0), c.group(0)
    if chat == tok.split(":")[0]:
        sys.exit("TELEGRAM_CHAT_ID berisi nomor bot. Isi dengan ID akun Telegram Anda.")
    return tok, chat


def cek_bot() -> str:
    """Tanya Telegram siapa pemilik token ini (getMe). Mengembalikan @username bot."""
    tok, _ = _rahasia()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getMe", timeout=30) as r:
            return "@" + json.loads(r.read())["result"]["username"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"token ditolak Telegram (HTTP {e.code}); pakai token terbaru dari @BotFather") from None


def _potong(teks: str) -> list[str]:
    bagian, cur = [], ""
    for baris in teks.split("\n"):
        if len(cur) + len(baris) + 1 > BATAS:
            bagian.append(cur)
            cur = ""
        cur += ("\n" if cur else "") + baris
    if cur:
        bagian.append(cur)
    return bagian


def _polos(teks: str) -> str:
    """Versi teks biasa (tanpa tag HTML) untuk cadangan bila format ditolak Telegram."""
    import html as _h
    return _h.unescape(re.sub(r"</?[a-z]+>", "", teks))


def _kirim_satu(tok: str, chat: str, isi: str, html_mode: bool) -> None:
    data = {"chat_id": chat, "text": isi, "disable_web_page_preview": "true"}
    if html_mode:
        data["parse_mode"] = "HTML"
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage",
                                 data=urllib.parse.urlencode(data).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            hasil = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            ket = json.loads(e.read()).get("description", "")
        except Exception:
            ket = ""
        raise RuntimeError(f"HTTP {e.code} {ket}".replace(tok, "***")) from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"jaringan: {e.reason}".replace(tok, "***")) from None
    if not hasil.get("ok"):
        raise RuntimeError(str(hasil.get("description")).replace(tok, "***"))


def kirim(teks: str) -> None:
    tok, chat = _rahasia()
    html_mode = "<b>" in teks or "<i>" in teks
    for isi in _potong(teks):
        try:
            _kirim_satu(tok, chat, isi, html_mode)
        except RuntimeError as e:
            if html_mode and "HTTP 400" in str(e):
                _kirim_satu(tok, chat, _polos(isi), False)   # format ditolak: kirim sebagai teks biasa
            else:
                raise
        time.sleep(1)


def utama() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--uji", action="store_true")
    a = ap.parse_args()
    if a.uji:
        tok, chat = _rahasia()
        print(f"token: {len(tok)} karakter, nomor bot {tok.split(':')[0]}; chat_id {len(chat)} digit")
        print(f"token dikenali sebagai {cek_bot()}")
        kirim("Uji kirim dari GitHub Actions: sistem IHSG tersambung.")
        print("pesan uji terkirim")
        return
    with sambung("analis") as kon, kon.cursor() as c:
        c.execute(
            """SELECT l.run_id, l.teks, r.tanggal, r.sesi FROM sinyal.laporan l JOIN sinyal.run r USING (run_id)
               WHERE l.status_kirim <> 'terkirim' AND l.percobaan < 5
                 AND r.tanggal >= current_date - 2 ORDER BY r.waktu_run""")
        antre = c.fetchall()
        for x in antre:
            try:
                kirim(x["teks"])
                c.execute("UPDATE sinyal.laporan SET status_kirim='terkirim', dikirim_at=now(), "
                          "percobaan=percobaan+1 WHERE run_id=%s", (x["run_id"],))
                print(f"{x['tanggal']} {x['sesi']}: terkirim")
            except Exception as e:
                c.execute("UPDATE sinyal.laporan SET status_kirim=%s, percobaan=percobaan+1 WHERE run_id=%s",
                          (f"gagal: {e}"[:300], x["run_id"]))
                print(f"{x['tanggal']} {x['sesi']}: GAGAL {e}")
            kon.commit()
        if not antre:
            print("tidak ada laporan yang menunggu")


if __name__ == "__main__":
    utama()
