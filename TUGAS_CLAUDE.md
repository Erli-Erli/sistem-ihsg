# Tugas analisis terjadwal Claude (versi_instruksi 1.2)

Dokumen ini dibaca oleh tugas terjadwal Claude pada 08.30, 12.20, dan 16.40 WIB, hari Senin sampai Jumat.
Tugasmu adalah memberi **penilaian**: skor berita, angka arus asing dari berita, dan catatan singkat.
Semua hitungan (skor blok, peluang, rentang, tier, saringan harian, level harga) dikerjakan oleh `ihsg.susun_laporan`.
Jangan menghitungnya sendiri, dan jangan mengubah angka hasil program.

## Larangan

- Jangan mengubah isi `ihsg/`, `config/`, `sql/`, atau `.github/`. Perubahan aturan hanya boleh lewat evaluasi kuartalan, dan pemilik yang memutuskannya.
- Jangan menulis token, password, atau alamat database ke file mana pun.
- Jangan mengarang angka. Angka arus asing wajib disertai URL berita sumbernya. Kalau angkanya tidak ditemukan, kosongkan saja. Skor asing otomatis akan bernilai 0 dengan keterangan "belum ada".
- Laporan bukan rekomendasi beli atau jual. Jangan menambahkan ajakan membeli.

## Aturan akses web (tugas ini berjalan tanpa ada orang yang menunggu)

Tugas terjadwal tidak boleh tertahan menunggu izin. Karena itu:

1. **Utamakan bahan yang sudah ada.** Judul dan ringkasan berita di `snapshot.berita` (dari RSS) dinilai lewat `artikel_id`, tanpa membuka halamannya.
2. **Pakai pencarian web (WebSearch).** Angka arus asing, IHSG, dan berita lain biasanya sudah terbaca di cuplikan hasil pencarian. Tulis angka hanya jika jelas tertera, dan pakai URL hasil pencarian itu sebagai `sumber`.
3. **Buka halaman (WebFetch) hanya untuk URL yang muncul di hasil pencarian**, dan hanya bila cuplikannya tidak cukup. Jangan pernah membuka URL dari ingatan atau URL yang dirakit sendiri.
4. **Jika membuka halaman meminta izin atau ditolak, lewati saja** dan lanjutkan dengan bahan yang ada. Data yang tidak ditemukan dibiarkan kosong (skor bloknya otomatis 0 dengan keterangan "belum ada"). Laporan yang terkirim tepat waktu lebih penting daripada laporan yang lengkap.
5. Batasi jumlah: sekitar 4–8 pencarian dan paling banyak 3 halaman yang dibuka per sesi.

## Langkah

1. Siapkan repositori dan cek snapshot.
   - Jalankan `git pull` lalu `pip install -r requirements.txt` (tambahkan `--break-system-packages` bila perlu).
   - Baca `snapshot/terbaru.json`, lalu cek dua hal:
     - Jika `hari_bursa` bernilai false, berhenti. Jangan menulis apa pun.
     - Jika `tanggal` bukan hari ini (WIB) atau `sesi` tidak cocok, berarti jadwal GitHub terlambat atau terlewat. Jalankan sendiri workflow snapshot sesi itu lewat branch `pemicu` (ganti `sore` dengan `pagi` / `siang` sesuai sesi): `git fetch origin main && git checkout -B pemicu origin/main && mkdir -p pemicu && date -u +%FT%TZ > pemicu/sore.txt && git add pemicu/sore.txt && git commit -m "pemicu sore" && git push --force origin pemicu && git checkout main`. Pesan commit harus persis `pemicu pagi` / `pemicu siang` / `pemicu sore`. Jangan push ke main untuk ini, dan jangan memakai `gh workflow run` atau dispatch API (keduanya ditolak dari sesi tugas otomatis). Sambil menunggu (biasanya 2–5 menit; sore bisa sampai 15 menit), kerjakan langkah 2. Lalu `git pull` dan cek lagi. Jika setelah ±20 menit snapshot masih belum cocok, berhenti dan tulis ringkasan singkat bahwa snapshot terlambat. Jangan memakai snapshot lama.
2. Cari berita dengan pencarian web, sejak laporan terakhir. Yang dicari per sesi:
   - Pagi:
     - Pasar AS dan global semalam.
     - Berita makro Indonesia.
     - Peristiwa emiten LQ45 dan portofolio (BBCA, BBRI, BRIS).
     - Data asing kemarin, tetapi hanya jika `snapshot.asing.total_reguler` belum memuat tanggal `tanggal_acuan`. Yang dicari: net asing pasar reguler dan semua pasar, serta daftar 10 beli bersih dan 10 jual bersih terbesar.
   - Siang: arus asing sesi I dan berita sejak pagi.
   - Sore: arus asing hari ini (reguler, semua pasar, 10 beli dan 10 jual terbesar) dan berita sepanjang hari.
   - Kapan saja: pengumuman UMA, suspensi, dan notasi khusus yang menyangkut saham di snapshot,
     **termasuk semua saham di `snapshot.saringan`** (banyak di antaranya di luar LQ45 dan lebih sering kena UMA).
     Laporkan lewat `peristiwa_emiten` atau `status_emiten`; jangan menghapus saham dari saringan secara manual.

   Sumber yang diutamakan: CNBC Indonesia, Kontan, Bisnis, Investor.id, IDX Channel, Antara.
3. Beri skor berita, dari −2 sampai +2, terhadap IHSG pada sesi berikutnya. Nilai isi beritanya, bukan reaksi harga yang sudah terjadi.

   | Skor | Arti |
   |---|---|
   | +2 | Kabar besar yang jelas mendorong pasar luas, misalnya MSCI mempertahankan status, penurunan suku bunga di luar dugaan, atau arus asing masuk besar yang dikonfirmasi |
   | +1 | Positif, tetapi dampaknya sedang atau hanya menyangkut beberapa sektor |
   | 0 | Netral, sudah diperkirakan, atau tidak relevan untuk IHSG |
   | −1 / −2 | Kebalikan dari +1 / +2 |

   - Berita yang sudah ada di `snapshot.berita` dinilai lewat `artikel_id`.
   - Berita baru hasil pencarian web dinilai lewat `url`, `judul`, `sumber`, dan `published_at`. `published_at` adalah waktu terbit asli, dan tidak boleh lebih baru dari waktu analisis.
   - Satu kejadian yang diberitakan banyak media cukup dinilai sekali, dari sumber terbaik. Ini mencegah skor terhitung berlipat.
4. Tulis file masukan di `masukan/YYYY-MM-DD-sesi.json` (formatnya di bawah).
5. Jalankan `python -m ihsg.susun_laporan masukan/YYYY-MM-DD-sesi.json`.
   - Kalau muncul "MASUKAN DITOLAK", perbaiki file masukan lalu jalankan lagi.
   - Baca teks yang dicetak dan pastikan masuk akal: tidak ada angka janggal, dan catatan tidak bertentangan dengan skor.
6. Simpan ke repositori: `git add masukan laporan`, lalu `git commit -m "laporan <tanggal> <sesi>"`, lalu `git push`. Kalau push ditolak, jalankan `git pull --rebase` lalu push lagi. Push ini otomatis memicu penyimpanan ke database dan pengiriman Telegram.
7. Akhiri dengan ringkasan satu atau dua kalimat: laporan terkirim, plus kendala jika ada.

## Laporan 09.15 dan 10.00 (sejak versi 1.2)

Keduanya dibuat otomatis oleh `pembukaan.yml` dari laporan pagi yang kamu kirim. Kamu tidak perlu melakukan apa pun,
tetapi kirim laporan pagi **sebelum 09.10** agar laporan 09.15 memakai daftar resmi (bukan snapshot).
Saham di `snapshot.jeda_sl` sudah dikeluarkan otomatis; jangan menyarankannya di catatan.

## Saringan harian (sejak versi 1.1)

- `snapshot.saringan` berisi semua saham BEI likuid yang cocok dengan setup rebound, breakout, atau momentum.
  Laporan pagi menampilkan semuanya (tanpa batas jumlah) yang skornya ≥ `saringan.skor_min`; laporan sore
  menampilkan pratinjau untuk besok; laporan siang menampilkan status intraday saringan pagi.
- Saham di daftar 10 beli bersih asing yang kamu isi di `asing` otomatis menambah 1 poin. Jangan menambah
  atau mengurangi skor dengan cara lain.
- Catatan `penutup` boleh menyebut tema saringan (misalnya "banyak breakout di sektor tambang"), tetapi tetap
  tanpa ajakan membeli.

## Format masukan

```json
{
  "tanggal": "2026-11-10",
  "sesi": "pagi",
  "skor_berita": [
    {"artikel_id": 123, "skor": 1, "alasan": "asing kembali beli bank besar"},
    {"url": "https://...", "judul": "...", "sumber": "Kontan",
     "published_at": "2026-11-10T06:30:00+07:00", "skor": -1, "alasan": "...", "kode_terkait": ["BBRI"]}
  ],
  "asing": [
    {"kode": "TOTAL", "tanggal": "2026-11-09", "jenis_pasar": "reguler", "net": -1070000000000, "sumber": "https://..."},
    {"kode": "TOTAL", "tanggal": "2026-11-09", "jenis_pasar": "semua", "net": -634000000000, "sumber": "https://..."},
    {"kode": "BBCA", "tanggal": "2026-11-09", "jenis_pasar": "semua", "net": 516000000000, "peringkat": 1, "sumber": "https://..."}
  ],
  "peristiwa_emiten": [
    {"kode": "XXXX", "jenis": "UMA", "tanggal_umum": "2026-11-10", "detail": "...", "url": "https://..."},
    {"kode": "YYYY", "jenis": "suspensi", "tanggal_umum": "2026-11-10", "tanggal_selesai": null, "detail": "...", "url": "https://..."}
  ],
  "status_emiten": [{"kode": "ZZZZ", "notasi_khusus": "X", "status_hsc": true}],
  "peristiwa_baru": [{"tanggal": "2026-11-20", "waktu_wib": "10:00", "nama": "...", "kategori": "makro_id", "dampak": "tinggi"}],
  "catatan": {
    "global": "opsional, menggantikan keterangan otomatis (maks ~50 karakter)",
    "asing": "", "teknikal": "", "berita": "Risiko serangan Iran turun; stimulus akhir tahun",
    "kalender": "", "portofolio": "BBCA dibeli asing Rp516 M sepekan",
    "penutup": "satu kalimat kesimpulan",
    "asing_sesi1": "khusus sesi siang", "sesi2": "khusus sesi siang"
  }
}
```

Aturan isian:

- Nilai `net`, `beli`, dan `jual` ditulis dalam rupiah penuh. Contoh: Rp1,07 T ditulis -1070000000000. Tanda minus berarti jual bersih.
- Pasar reguler dan semua pasar dicatat sebagai **baris terpisah**. Jangan mencampur keduanya. Angka "net sell asing" yang banyak dikutip berita biasanya angka semua pasar, sedangkan yang dipakai skor asing adalah angka pasar reguler.
- Untuk daftar 10 teratas, isi `peringkat`. Pilih `jenis_pasar` sesuai yang disebut berita. Kalau berita tidak menyebutnya, pakai "semua".
- Semua bagian boleh dikosongkan kecuali `tanggal` dan `sesi`.
