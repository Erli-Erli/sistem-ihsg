-- Sistem Analisis IHSG — Fase 1
-- Struktur database. Jalankan sekali sebagai pemilik (Neon: SQL Editor).
-- Aman dijalankan ulang: semua memakai IF NOT EXISTS.
--
-- Aturan umum: setiap baris data menyimpan kapan informasi terbit
-- (tanggal / published_at), kapan sistem mengambilnya (fetched_at), dan sumbernya.

CREATE SCHEMA IF NOT EXISTS master;
CREATE SCHEMA IF NOT EXISTS pasar;
CREATE SCHEMA IF NOT EXISTS berita;
CREATE SCHEMA IF NOT EXISTS kepemilikan;
CREATE SCHEMA IF NOT EXISTS kalender;
CREATE SCHEMA IF NOT EXISTS sinyal;

-- ───────────────────────── master ─────────────────────────
CREATE TABLE IF NOT EXISTS master.emiten (
    kode            text PRIMARY KEY,               -- 'BBCA', atau 'IHSG' untuk indeks
    nama            text,
    sektor          text,
    papan           text,                           -- Utama / Pengembangan / Akselerasi / Pemantauan Khusus
    notasi_khusus   text,                           -- kosong = tidak ada
    status_hsc      boolean NOT NULL DEFAULT false, -- masuk daftar High Shareholding Concentration
    free_float_pct  numeric(6,2),
    lq45            boolean NOT NULL DEFAULT false,
    portofolio      boolean NOT NULL DEFAULT false,
    diperbarui_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS master.sumber (
    id      serial PRIMARY KEY,
    nama    text NOT NULL UNIQUE,
    url     text,
    jenis   text NOT NULL                           -- rss / yfinance / berita / manual
);

-- Daftar pantau 7 saham, dipilih otomatis setiap Senin
CREATE TABLE IF NOT EXISTS master.daftar_pantau (
    minggu_mulai    date NOT NULL,                  -- tanggal Senin
    kode            text NOT NULL REFERENCES master.emiten(kode),
    peringkat       smallint NOT NULL,
    alasan          text,
    dipilih_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (minggu_mulai, kode)
);

-- ───────────────────────── pasar ─────────────────────────
CREATE TABLE IF NOT EXISTS pasar.harga_harian (
    kode        text NOT NULL,                      -- 'IHSG' untuk ^JKSE
    tanggal     date NOT NULL,
    open        numeric(14,2),
    high        numeric(14,2),
    low         numeric(14,2),
    close       numeric(14,2) NOT NULL,
    volume      bigint,                             -- lembar saham
    nilai       numeric(20,0),                      -- perkiraan nilai transaksi (Rp) = close × volume
    sumber      text NOT NULL DEFAULT 'yfinance',
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kode, tanggal)
);

CREATE TABLE IF NOT EXISTS pasar.global_harian (
    simbol          text NOT NULL,                  -- 'EIDO', '^GSPC', ...
    tanggal         date NOT NULL,                  -- tanggal perdagangan di bursa asalnya
    close           numeric(16,4) NOT NULL,
    perubahan_pct   numeric(9,4),
    sumber          text NOT NULL DEFAULT 'yfinance',
    fetched_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (simbol, tanggal)
);

CREATE TABLE IF NOT EXISTS pasar.asing_harian (
    kode         text NOT NULL,                     -- kode saham, atau 'TOTAL' untuk seluruh pasar
    tanggal      date NOT NULL,
    jenis_pasar  text NOT NULL CHECK (jenis_pasar IN ('reguler','negosiasi','semua')),
    beli         numeric(20,0),                     -- Rp
    jual         numeric(20,0),                     -- Rp
    net          numeric(20,0) NOT NULL,            -- Rp, positif = beli bersih
    peringkat    smallint,                          -- posisi di daftar 10 teratas berita (jika ada)
    sumber       text NOT NULL,                     -- URL berita
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kode, tanggal, jenis_pasar)
);

-- ───────────────────────── berita ─────────────────────────
CREATE TABLE IF NOT EXISTS berita.artikel (
    id            bigserial PRIMARY KEY,
    url           text NOT NULL UNIQUE,
    judul         text NOT NULL,
    sumber        text NOT NULL,
    published_at  timestamptz,                      -- waktu terbit asli (untuk cegah "mengintip masa depan")
    fetched_at    timestamptz NOT NULL DEFAULT now(),
    ringkasan     text,
    kode_terkait  text[] NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS artikel_published_idx ON berita.artikel (published_at DESC);

CREATE TABLE IF NOT EXISTS berita.skor (
    artikel_id       bigint NOT NULL REFERENCES berita.artikel(id),
    skor             smallint NOT NULL CHECK (skor BETWEEN -2 AND 2),
    target           text NOT NULL DEFAULT 'IHSG',  -- IHSG atau kode saham
    alasan           text,
    versi_instruksi  text NOT NULL,
    dinilai_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (artikel_id, target, versi_instruksi)
);

-- ───────────────────────── kepemilikan ─────────────────────────
CREATE TABLE IF NOT EXISTS kepemilikan.pemegang (
    kode        text NOT NULL,
    tanggal     date NOT NULL,
    pemegang    text NOT NULL,
    persen      numeric(7,4) NOT NULL,
    sumber      text NOT NULL,
    fetched_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (kode, tanggal, pemegang)
);

CREATE TABLE IF NOT EXISTS kepemilikan.peristiwa_emiten (
    id               bigserial PRIMARY KEY,
    kode             text NOT NULL,
    jenis            text NOT NULL,                 -- UMA / suspensi / buka_suspensi / RUPS / rights_issue / dividen / notasi
    tanggal_umum     date NOT NULL,                 -- tanggal diumumkan
    tanggal_efektif  date,
    tanggal_selesai  date,                          -- untuk UMA/suspensi: kapan berakhir (kosong = masih berlaku)
    detail           text,
    url              text,
    fetched_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (kode, jenis, tanggal_umum)
);

-- ───────────────────────── kalender ─────────────────────────
CREATE TABLE IF NOT EXISTS kalender.libur_bursa (
    tanggal     date PRIMARY KEY,
    keterangan  text NOT NULL,
    status      text NOT NULL DEFAULT 'resmi' CHECK (status IN ('resmi','sementara'))
);

CREATE TABLE IF NOT EXISTS kalender.peristiwa (
    id          bigserial PRIMARY KEY,
    tanggal     date NOT NULL,
    waktu_wib   time,
    nama        text NOT NULL,
    kategori    text NOT NULL,                      -- makro_id / makro_as / bank_sentral / indeks / emiten / pasar
    dampak      text NOT NULL CHECK (dampak IN ('tinggi','sedang')),
    hasil       text,
    UNIQUE (tanggal, nama)
);

-- ───────────────────────── sinyal (ditulis analisis) ─────────────────────────
CREATE TABLE IF NOT EXISTS sinyal.run (
    run_id           bigserial PRIMARY KEY,
    tanggal          date NOT NULL,
    sesi             text NOT NULL CHECK (sesi IN ('pagi','siang','sore')),
    waktu_run        timestamptz NOT NULL,
    versi_aturan     text NOT NULL,
    versi_instruksi  text NOT NULL,
    data_asof        timestamptz,
    berkas           text,                          -- path file laporan di GitHub
    commit_sha       text,
    berkas_hash      text,                        -- sha256 isi file, untuk deteksi revisi
    UNIQUE (tanggal, sesi)
);

CREATE TABLE IF NOT EXISTS sinyal.skor_blok (
    run_id      bigint NOT NULL REFERENCES sinyal.run(run_id) ON DELETE CASCADE,
    blok        text NOT NULL,                      -- global / asing / teknikal / berita / kalender / gabungan
    target      text NOT NULL DEFAULT 'IHSG',
    skor        numeric(6,3),
    keterangan  text,
    data_asof   timestamptz,
    PRIMARY KEY (run_id, blok, target)
);

CREATE TABLE IF NOT EXISTS sinyal.prediksi (
    prediksi_id     bigserial PRIMARY KEY,
    run_id          bigint NOT NULL REFERENCES sinyal.run(run_id) ON DELETE CASCADE,
    target          text NOT NULL DEFAULT 'IHSG',
    horizon         text NOT NULL,                  -- penutupan_hari_ini / penutupan_besok
    tanggal_target  date NOT NULL,                  -- hari bursa yang penutupannya diuji
    arah            text NOT NULL CHECK (arah IN ('naik','turun','netral')),
    peluang_naik    numeric(5,4) NOT NULL CHECK (peluang_naik BETWEEN 0 AND 1),
    rentang_bawah   numeric(14,2),
    rentang_atas    numeric(14,2),
    harga_acuan     numeric(14,2) NOT NULL,
    volatilitas_tinggi boolean NOT NULL DEFAULT false,
    UNIQUE (run_id, target, horizon)
);

CREATE TABLE IF NOT EXISTS sinyal.hasil (
    prediksi_id    bigint PRIMARY KEY REFERENCES sinyal.prediksi(prediksi_id) ON DELETE CASCADE,
    harga_aktual   numeric(14,2) NOT NULL,
    naik_aktual    boolean NOT NULL,
    arah_benar     boolean,                         -- kosong jika arah 'netral'
    dalam_rentang  boolean,
    skor_brier     numeric(6,4) NOT NULL,
    dinilai_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sinyal.laporan (
    run_id        bigint PRIMARY KEY REFERENCES sinyal.run(run_id) ON DELETE CASCADE,
    teks          text NOT NULL,
    dikirim_at    timestamptz,
    status_kirim  text NOT NULL DEFAULT 'menunggu',  -- menunggu / terkirim / gagal: <pesan>
    percobaan     smallint NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sinyal.kandidat (
    kandidat_id     bigserial PRIMARY KEY,
    run_id          bigint NOT NULL REFERENCES sinyal.run(run_id) ON DELETE CASCADE,
    tanggal         date NOT NULL,                  -- hari bursa kandidat berlaku
    kode            text NOT NULL,
    tier            smallint NOT NULL CHECK (tier BETWEEN 1 AND 4),
    poin_kriteria   smallint NOT NULL,
    kriteria        text[] NOT NULL DEFAULT '{}',   -- nama kriteria yang terpenuhi
    harga_acuan     numeric(14,2) NOT NULL,
    support         numeric(14,2) NOT NULL,
    sumber_support  text NOT NULL,
    masuk_bawah     numeric(14,2) NOT NULL,
    masuk_atas      numeric(14,2) NOT NULL,
    stop_loss       numeric(14,2) NOT NULL,
    tp1             numeric(14,2) NOT NULL,
    tp2             numeric(14,2) NOT NULL,
    atr             numeric(14,2) NOT NULL,
    lot_contoh      integer NOT NULL,
    label           text,
    UNIQUE (run_id, kode)
);

CREATE TABLE IF NOT EXISTS sinyal.hasil_kandidat (
    kandidat_id     bigint PRIMARY KEY REFERENCES sinyal.kandidat(kandidat_id) ON DELETE CASCADE,
    zona_tersentuh  boolean NOT NULL,
    harga_masuk     numeric(14,2),
    hasil_pertama   text,                           -- TP1 / SL / waktu / tidak_masuk
    hari_ke         smallint,
    hasil_r         numeric(8,3),
    dinilai_at      timestamptz NOT NULL DEFAULT now()
);
