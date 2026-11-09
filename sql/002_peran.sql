-- Tiga peran akses. Jalankan sebagai pemilik SETELAH 001_skema.sql.
--
-- Jangan ketik password di file ini. Jalankan  python alat/siapkan_peran.py
-- di komputer Anda: skrip itu membuat password acak, lalu mencetak versi file ini
-- yang sudah terisi (untuk ditempel di Neon SQL Editor) dan alamat koneksi
-- untuk GitHub Secrets. Peran dibuat lewat SQL (bukan tombol "New role" di Neon)
-- supaya tidak otomatis mendapat hak neon_superuser.

DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'etl_penulis') THEN
    CREATE ROLE etl_penulis LOGIN PASSWORD '__PW_ETL__';
  ELSE
    ALTER ROLE etl_penulis LOGIN PASSWORD '__PW_ETL__';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'claude_analis') THEN
    CREATE ROLE claude_analis LOGIN PASSWORD '__PW_ANALIS__';
  ELSE
    ALTER ROLE claude_analis LOGIN PASSWORD '__PW_ANALIS__';
  END IF;
END $$;

-- Nama database di Neon biasanya neondb
GRANT CONNECT ON DATABASE neondb TO etl_penulis, claude_analis;

-- ── etl_penulis: skrip pengambil data (GitHub Actions) ──
-- Tambah dan ubah data di master, pasar, berita, kepemilikan, kalender. Tidak bisa menghapus.
GRANT USAGE ON SCHEMA master, pasar, berita, kepemilikan, kalender TO etl_penulis;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA master, pasar, berita, kepemilikan, kalender TO etl_penulis;
REVOKE INSERT, UPDATE ON berita.skor FROM etl_penulis;      -- skor berita hanya dari analisis
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA master, pasar, berita, kepemilikan, kalender TO etl_penulis;
-- daftar pantau mingguan diganti utuh, jadi boleh hapus baris di tabel itu saja
GRANT DELETE ON master.daftar_pantau TO etl_penulis;

-- ── claude_analis: analisis, evaluasi, pengiriman laporan ──
-- Baca semua; tulis hanya di skema sinyal dan berita.skor.
GRANT USAGE ON SCHEMA master, pasar, berita, kepemilikan, kalender, sinyal TO claude_analis;
GRANT SELECT ON ALL TABLES IN SCHEMA master, pasar, berita, kepemilikan, kalender, sinyal TO claude_analis;
GRANT INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA sinyal TO claude_analis;
GRANT INSERT, UPDATE ON berita.skor TO claude_analis;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA sinyal TO claude_analis;
-- baca urutan nomor di skema lain (dibutuhkan pg_dump untuk cadangan mingguan)
GRANT SELECT ON ALL SEQUENCES IN SCHEMA master, pasar, berita, kepemilikan, kalender TO claude_analis;

-- Tabel yang ditambahkan nanti otomatis mengikuti aturan yang sama
ALTER DEFAULT PRIVILEGES IN SCHEMA master, pasar, berita, kepemilikan, kalender
  GRANT SELECT, INSERT, UPDATE ON TABLES TO etl_penulis;
ALTER DEFAULT PRIVILEGES IN SCHEMA master, pasar, berita, kepemilikan, kalender, sinyal
  GRANT SELECT ON TABLES TO claude_analis;
ALTER DEFAULT PRIVILEGES IN SCHEMA sinyal
  GRANT INSERT, UPDATE, DELETE ON TABLES TO claude_analis;
ALTER DEFAULT PRIVILEGES IN SCHEMA sinyal
  GRANT USAGE, SELECT ON SEQUENCES TO claude_analis;
ALTER DEFAULT PRIVILEGES IN SCHEMA master, pasar, berita, kepemilikan, kalender
  GRANT USAGE, SELECT ON SEQUENCES TO etl_penulis;
