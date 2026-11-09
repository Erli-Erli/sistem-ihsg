"""Jalankan SEKALI di komputer Anda (bukan di GitHub), tanpa internet:

    py alat\\siapkan_peran.py      (hasil ditulis ke hasil.txt)

1. Tempel alamat koneksi pemilik dari Neon (Dashboard → Connect → salin "Connection string").
2. Skrip membuat dua password acak dan mencetak:
   - SQL untuk ditempel di Neon SQL Editor (membuat peran etl_penulis dan claude_analis)
   - dua alamat koneksi untuk GitHub Secrets: DATABASE_URL_ETL dan DATABASE_URL_ANALIS
Hasilnya ditulis ke hasil.txt di folder ini. Jangan kirim ke chat; hapus file itu setelah dipakai.
"""
import re
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

AKAR = Path(__file__).resolve().parent.parent


def ganti_user(url: str, user: str, pw: str) -> str:
    u = urlsplit(url)
    # sambungan langsung, bukan lewat pooler (lebih stabil untuk skrip terjadwal)
    host = u.hostname.replace("-pooler.", ".") + (f":{u.port}" if u.port else "")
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
    if not u.hostname or not u.path.strip("/"):
        sys.exit("Alamat tidak lengkap (perlu host dan nama database). "
                 "Contoh: postgresql://neondb_owner:xxx@ep-xxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require")
    db = u.path.strip("/")
    pw_etl, pw_an = secrets.token_urlsafe(24), secrets.token_urlsafe(24)

    sql = (AKAR / "sql" / "002_peran.sql").read_text(encoding="utf-8")
    sql = sql.replace("__PW_ETL__", pw_etl).replace("__PW_ANALIS__", pw_an).replace("DATABASE neondb", f"DATABASE {db}")

    out_lines = []
    out = lambda *a: out_lines.append(" ".join(str(x) for x in a))
    garis = "=" * 70
    out(f"\n{garis}\nLANGKAH A — tempel SEMUA teks di antara garis ini ke Neon SQL Editor, lalu Run\n{garis}")
    out(sql)
    out(f"{garis}\nLANGKAH B — isi GitHub Secrets (Settings → Secrets and variables → Actions)\n{garis}")
    out("Nama : DATABASE_URL_ETL")
    out("Nilai:", ganti_user(url, "etl_penulis", pw_etl))
    out()
    out("Nama : DATABASE_URL_ANALIS")
    out("Nilai:", ganti_user(url, "claude_analis", pw_an))
    out(garis)
    out("Setelah semua tersimpan di GitHub, hapus file ini (del hasil.txt).")
    berkas = Path.cwd() / "hasil.txt"
    berkas.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    print(f"Selesai. Hasil ditulis ke {berkas}")
    print("Buka dengan: notepad hasil.txt")


if __name__ == "__main__":
    main()
