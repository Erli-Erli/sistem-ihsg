"""Jalankan SEKALI di komputer Anda (bukan di GitHub), tanpa internet:

    python alat/siapkan_peran.py

1. Tempel alamat koneksi pemilik dari Neon (Dashboard → Connect → salin "Connection string").
2. Skrip membuat dua password acak dan mencetak:
   - SQL untuk ditempel di Neon SQL Editor (membuat peran etl_penulis dan claude_analis)
   - dua alamat koneksi untuk GitHub Secrets: DATABASE_URL_ETL dan DATABASE_URL_ANALIS
Hasilnya hanya tampil di layar Anda. Jangan kirim ke chat atau simpan di repositori.
"""
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

AKAR = Path(__file__).resolve().parent.parent


def ganti_user(url: str, user: str, pw: str) -> str:
    u = urlsplit(url)
    host = u.hostname + (f":{u.port}" if u.port else "")
    q = u.query or "sslmode=require"
    if "sslmode" not in q:
        q += "&sslmode=require"
    return urlunsplit((u.scheme, f"{user}:{pw}@{host}", u.path, q, ""))


def baca_alamat() -> str:
    """Terima tempelan dalam bentuk apa pun (psql '...', DATABASE_URL=..., berkutip) dan ambil alamatnya."""
    for _ in range(3):
        # pertanyaan ditulis ke stderr agar tetap terlihat walau keluaran dialihkan ke file
        print("Tempel connection string Neon (pemilik), lalu Enter:", file=sys.stderr)
        teks = input("> ").strip()
        m = re.search(r"postgres(?:ql)?://[^\s'\"]+", teks)
        if m:
            return m.group(0)
        if not teks:
            print("Belum ada yang ditempel. Klik kanan sekali untuk menempel, lalu Enter.", file=sys.stderr)
        else:
            print("Teks yang ditempel tidak memuat alamat postgresql://... Salin lagi dari tombol Connect di Neon.",
                  file=sys.stderr)
    sys.exit("Berhenti setelah 3 percobaan.")


def main():
    url = baca_alamat()
    u = urlsplit(url)
    if not u.hostname or not u.path.strip("/") or not u.password:
        sys.exit("Alamat tidak lengkap (perlu nama pengguna, password, host, dan nama database). "
                 "Contoh: postgresql://neondb_owner:xxx@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require")
    db = u.path.strip("/")
    pw_etl, pw_an = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    sql = (AKAR / "sql" / "002_peran.sql").read_text(encoding="utf-8")
    sql = sql.replace("__PW_ETL__", pw_etl).replace("__PW_ANALIS__", pw_an).replace("DATABASE neondb", f"DATABASE {db}")

    garis = "=" * 70
    print("Selesai. Buka hasilnya dengan: notepad hasil.txt", file=sys.stderr)
    print(f"\n{garis}\nLANGKAH A — tempel SEMUA teks di antara garis ini ke Neon SQL Editor, lalu Run\n{garis}")
    print(sql)
    print(f"{garis}\nLANGKAH B — isi GitHub Secrets (Settings → Secrets and variables → Actions)\n{garis}")
    print("Nama : DATABASE_URL_ETL")
    print("Nilai:", ganti_user(url, "etl_penulis", pw_etl))
    print()
    print("Nama : DATABASE_URL_ANALIS")
    print("Nilai:", ganti_user(url, "claude_analis", pw_an))
    print(garis)
    print("Setelah semua tersimpan di GitHub, hapus file ini (del hasil.txt).")


if __name__ == "__main__":
    main()
