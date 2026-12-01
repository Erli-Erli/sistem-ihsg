# Sistem Analisis IHSG — Fase 1

Sistem ini mengirim laporan IHSG ke Telegram tiga kali setiap hari bursa. Setiap laporan memuat skor per blok, peluang arah, rentang harga, kandidat rebound LQ45 dengan tier, dan **saringan harian** semua saham BEI likuid (tanpa batas jumlah). Semua prediksi dicatat lalu dinilai otomatis.

Sistem ini alat bantu analisis. Ia **tidak mengeksekusi order**, dan laporannya bukan rekomendasi beli atau jual.

## Cara kerja

| WIB | Yang berjalan | Di mana |
|---|---|---|
| 07.35 | Ambil harga, data global, dan berita, lalu tulis snapshot pagi | GitHub Actions `pagi.yml` |
| 08.30 | Claude membaca snapshot, mencari berita, dan menyusun laporan pagi | Tugas terjadwal Claude |
| 09.15 | Laporan pembukaan otomatis: status daftar pagi menurut cara dibuka + saham baru yang bergerak (tanpa Claude) | `pembukaan.yml` |
| 10.00 | Pesan saham baru pola 10.00, **hanya dikirim bila ada** | `pembukaan.yml` |
| 12.02 | Ambil berita dan harga sesi I, lalu tulis snapshot siang | `siang.yml` |
| 12.20 | Laporan siang | Claude |
| 16.15 | Ambil harga penutupan, nilai prediksi, lalu tulis snapshot sore | `sore.yml` |
| 16.40 | Laporan sore dan prediksi besok | Claude |
| setiap laporan masuk | Simpan ke database, lalu kirim ke Telegram | `laporan.yml` |
| Sabtu 09.00 | Cadangan database dan ringkasan evaluasi mingguan | `mingguan.yml` |

Claude tidak pernah memegang password database. Pertukaran data berjalan lewat file di repositori ini:

- Claude membaca `snapshot/`.
- Claude menulis ke `masukan/` dan `laporan/`.
- GitHub Actions memindahkan isinya ke database Neon.

## Isi folder

- `sql/`: struktur tabel (`001_skema.sql`) dan tiga peran akses (`002_peran.sql`).
- `ihsg/`: program Python.
  - Pengambilan data: `ambil_harga`, `ambil_berita`.
  - Aturan skor: `aturan`.
  - Penyusunan: `snapshot`, `susun_laporan`.
  - Penyimpanan dan pengiriman: `simpan_laporan`, `kirim_telegram`.
  - Penilaian: `evaluasi`.
  - Daftar pantau: `pilih_pantau`.
  - Saringan harian: `aturan.nilai_saringan` (dipanggil `snapshot`), uji ulang dengan `alat/uji_saringan.py`.
  - Laporan 09.15 dan 10.00: `pembukaan` (hasil disimpan di folder `pembukaan/`).
  - Rekap 5 hari (laporan sore) dan jeda saham setelah kena SL: `rekap`.
- `config/`: daftar saham (LQ45 periode Nov 2026–Jan 2027 ditambah portofolio), semua saham BEI untuk saringan (`semesta.csv`), simbol global, sumber RSS, libur bursa, kalender peristiwa, dan angka aturan (`pengaturan.json`).
- `TUGAS_CLAUDE.md`: instruksi untuk tugas terjadwal Claude.
- `alat/siapkan_peran.py`: pembuat password peran. Jalankan di komputer Anda.

## Langkah setup

### 1. Neon (database)

1. Masuk ke neon.tech, lalu buat project bernama `ihsg`.
   - Region: **AWS Asia Pacific (Singapore)**.
   - Versi Postgres: biarkan bawaan.
2. Buka **SQL Editor**, salin seluruh isi `sql/001_skema.sql`, lalu tekan **Run**.
3. Buka **Dashboard → Connect**, lalu salin *connection string* (diawali `postgresql://neondb_owner:...`).
4. Di komputer Anda, buka folder ini di terminal, lalu jalankan:
   ```
   python alat/siapkan_peran.py
   ```
   - Tempel connection string tadi, lalu tekan Enter.
   - Skrip mencetak **Langkah A**, yaitu teks SQL. Salin seluruhnya ke Neon SQL Editor, lalu tekan **Run**.
   - Skrip juga mencetak **Langkah B**, yaitu dua alamat koneksi. Biarkan jendela terminal terbuka untuk langkah 2.

   > Jangan tempel connection string atau hasil skrip ini ke chat mana pun, termasuk ke Claude.

5. Jalankan juga `sql/003_saringan.sql` di SQL Editor (tabel pencatat saringan harian).

### 2. GitHub Secrets

Di repositori `sistem-ihsg`, buka **Settings → Secrets and variables → Actions → New repository secret**. Isi empat secret berikut:

| Nama | Isi |
|---|---|
| `DATABASE_URL_ETL` | alamat `etl_penulis` dari Langkah B |
| `DATABASE_URL_ANALIS` | alamat `claude_analis` dari Langkah B |
| `TELEGRAM_BOT_TOKEN` | token bot dari BotFather (pakai token **baru**, lihat catatan keamanan) |
| `TELEGRAM_CHAT_ID` | ID chat Telegram Anda |

### 3. Uji

1. Buka **Actions → Uji sambungan → Run workflow**. Jika berhasil, pesan uji masuk ke Telegram Anda.
2. Buka **Actions → Pagi → Run workflow** sekali. Jalankan pertama ini mengisi riwayat harga sekitar 14 bulan untuk menghitung MA200, jadi butuh beberapa menit.

### 4. Tugas terjadwal Claude

Setelah GitHub tersambung ke Claude, Claude membuat tiga tugas terjadwal (08.30, 12.20, 16.40 WIB, Senin–Jumat). Ketiganya menjalankan `TUGAS_CLAUDE.md`.

## Catatan keamanan

- Token bot yang pernah terlihat di chat atau tangkapan layar harus dicabut. Caranya: di BotFather, kirim `/revoke`, lalu pilih bot. Simpan token barunya hanya di GitHub Secrets.
- Peran `etl_penulis` tidak bisa menghapus data dan tidak bisa menulis hasil analisis.
- Peran `claude_analis` hanya bisa menulis ke skema `sinyal` dan ke tabel `berita.skor`.
- Repositori harus **private**.

## Jika ada masalah

| Gejala | Periksa |
|---|---|
| Laporan tidak masuk Telegram | Buka Actions → Laporan, lalu lihat langkah `kirim_telegram`. Pengiriman yang gagal diulang otomatis pukul 08.55, 12.55, dan 16.55. |
| Laporan berisi "⚠ Data IHSG terakhir ..." | yfinance terlambat. Jalankan workflow Sore manual setelah 16.30. |
| Berita RSS "GAGAL" di log | Alamat RSS di `config/rss.csv` mungkin berubah. Sumber lain tetap berjalan, dan Claude tetap mencari berita lewat web. |
| Daftar LQ45 berganti (Februari, Mei, Agustus, November) | Perbarui `config/emiten.csv`. |
| Saham baru IPO tidak pernah muncul di saringan | Jalankan `python -m ihsg.perbarui_semesta` di komputer Anda, lalu commit `config/semesta.csv`. |
| Log Actions: "tabel sinyal.saringan belum ada" | Jalankan `sql/003_saringan.sql` di Neon SQL Editor. |
| Saringan terlalu panjang atau terlalu pendek | Ubah `saringan.skor_min` di `config/pengaturan.json` (3 = bawaan, 2 = lebih banyak saham, 4 = lebih ketat). `maks_tampil` 0 berarti tanpa batas. |

## Kirim pratinjau saringan kapan saja

Buka **Actions → Pratinjau saringan → Run workflow**. Workflow menghitung saringan dari penutupan terakhir yang sudah final, lalu mengirimnya ke Telegram. Database dan laporan tidak diubah.

## Laporan pembukaan (sejak aturan 1.2)

- **Sejak 1.3** saringan dibagi dua. **Rebound** = rencana beli pagi (urut skor). **Breakout/momentum** = tidak dikejar pagi, hanya SL/TP bagi yang sudah memegang (urut RSI), karena kenaikan lanjutannya biasanya sudah terjadi saat pembukaan. Rekap sore dan jeda SL hanya menghitung rebound.
- **08.30**: setiap saham saringan rebound punya rencana menurut harga pembukaan. Dibuka turun lebih dari 1% = masuk awal; dibuka naik lebih dari 1% = lewati; di antaranya = tunggu laporan 09.15.
- **09.15**: status setiap saham daftar pagi, plus saham baru yang naik ≥2% dari harga buka dengan volume ramai dan masih dekat harga tertinggi pagi.
- **10.00**: saham baru yang naik 3–7% dari kemarin dengan volume ≥30% rata-rata harian dan dekat harga tertinggi pagi. Tidak ada pesan bila tidak ada saham.
- Saham yang kena SL tidak direkomendasikan lagi selama 5 hari bursa (`jeda_setelah_sl_hari`).
- Laporan sore memuat rekap 5 hari bursa: berapa yang dikirim, kena target, kena SL, masih berjalan.
- Pemicu: dua tugas terjadwal Claude (09.12 dan 09.56 WIB, Senin–Jumat) mendorong commit kecil ke branch `pemicu`. Jadwal GitHub di repositori ini terlambat 6–9 jam, sedangkan push langsung diproses. Jangan menghapus branch `pemicu`; isinya memang hanya file waktu.
- Saham dengan skor tepat di bawah ambang ditampilkan satu baris sebagai "Pantauan" (bukan rekomendasi; uji setahun menunjukkan skor 2 lebih buruk dari rata-rata).
- Kirim ulang manual: **Actions → Pembukaan → Run workflow**, pilih 0915 atau 1000 (centang "paksa" bila laporan jam itu sudah terkirim). Bila jadwal GitHub terlambat melewati jendela waktunya (lihat `pembukaan.jendela` di pengaturan), laporan otomatis dilewati agar tidak mengirim data basi.
