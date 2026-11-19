-- Saringan harian (versi_aturan 1.1). Jalankan sekali di Neon SQL Editor sebagai pemilik,
-- setelah 001_skema.sql dan 002_peran.sql. Aman dijalankan berulang.
-- Sebelum tabel ini ada, laporan tetap terkirim; saringan hanya belum dicatat dan dinilai.

CREATE TABLE IF NOT EXISTS sinyal.saringan (
    saringan_id     bigserial PRIMARY KEY,
    run_id          bigint NOT NULL REFERENCES sinyal.run(run_id) ON DELETE CASCADE,
    tanggal         date NOT NULL,                  -- hari bursa saringan berlaku
    kode            text NOT NULL,
    peringkat       smallint NOT NULL,
    setup           text[] NOT NULL,                -- rebound / breakout / momentum
    skor            smallint NOT NULL,
    alasan          text,
    harga_acuan     numeric(14,2) NOT NULL,         -- penutupan hari bursa sebelumnya
    chg_pct         numeric(8,2),
    vol_x           numeric(8,2),
    rsi14           numeric(6,1),
    masuk_bawah     numeric(14,2) NOT NULL,
    masuk_atas      numeric(14,2) NOT NULL,
    stop_loss       numeric(14,2) NOT NULL,
    tp1             numeric(14,2) NOT NULL,
    tp2             numeric(14,2) NOT NULL,
    atr             numeric(14,2) NOT NULL,
    lot_contoh      integer,
    UNIQUE (run_id, kode)
);
CREATE INDEX IF NOT EXISTS saringan_tanggal ON sinyal.saringan (tanggal);

CREATE TABLE IF NOT EXISTS sinyal.hasil_saringan (
    saringan_id     bigint PRIMARY KEY REFERENCES sinyal.saringan(saringan_id) ON DELETE CASCADE,
    chg_hari_1      numeric(8,2),                   -- penutupan hari berlaku vs harga_acuan (%)
    high_hari_1     numeric(8,2),                   -- harga tertinggi hari berlaku vs harga_acuan (%)
    chg_hari_5      numeric(8,2),                   -- penutupan hari ke-5 vs harga_acuan (%)
    zona_tersentuh  boolean NOT NULL,
    harga_masuk     numeric(14,2),
    hasil_pertama   text,                           -- TP1 / SL / waktu / tidak_masuk
    hari_ke         smallint,
    hasil_r         numeric(8,3),
    dinilai_at      timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE, DELETE ON sinyal.saringan, sinyal.hasil_saringan TO claude_analis;
GRANT USAGE, SELECT ON SEQUENCE sinyal.saringan_saringan_id_seq TO claude_analis;
