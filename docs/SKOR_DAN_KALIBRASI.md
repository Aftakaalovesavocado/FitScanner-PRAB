# Skor dan status FIT-SCAN

Implementasi: 21 Oktober 2026. Mesin skor, API, CSV, dan tampilan tersedia.
**Konfigurasi penelitian masih dinonaktifkan karena belum ada referensi kalibrasi empiris.**

Pembaruan 27 Oktober: lima profil uji mempunyai konfigurasi eksperimen terpisah
yang telah disetujui pengguna. Skor gabungan muncul sejak sesi pertama yang
memenuhi syarat dengan label **Skor eksperimen — belum tervalidasi**, tanpa
menunggu 7 sesi. Referensi: [PARAMETER_EKSPERIMEN.md](PARAMETER_EKSPERIMEN.md).
Pernyataan belum terkalibrasi di bawah berlaku untuk jalur penelitian/ID lain.

## Jalur penelitian dan ID di luar lima profil eksperimen

- Peserta: kartu **Skor sesi — / 100 · Belum terkalibrasi**, kartu tren dan alasannya, serta metrik asli.
- Operator: kolom skor sesi, tren, status skor, dan kualitas teknis; detail menambahkan ringkasan operator dan referensi/komponen jika tersedia.
- Tidak ada angka pengganti, bobot yang dibagikan ulang, atau keputusan FIT/UNFIT otomatis.
- Riwayat tetap data individu lokal tanpa autentikasi; akses operator harus dibatasi secara operasional.

## Menjalankan

Dari PowerShell, hentikan server versi lama dengan Ctrl+C terlebih dahulu.

```powershell
cd "<PROJECT_ROOT>"
# Lihat hasil lama tanpa mengaktifkan kamera:
.\.venv\Scripts\python.exe kiosk.py --serve-only --no-warmup --no-show
```

Buka http://127.0.0.1:8765/results kemudian Ctrl+F5.

Untuk sesi baru, hentikan server di atas lalu jalankan:

```powershell
.\.venv\Scripts\python.exe kiosk.py --nim TEST7
```

Buka http://127.0.0.1:8765/. ID TEST adalah pengembangan dan tidak masuk tren penelitian.

## Status API dan perilaku

| status | Skor | Arti |
|---|---|---|
| uncalibrated | null | Konfigurasi belum ada atau disabled |
| configuration_error | null | Konfigurasi aktif tetapi metadata/batas/bobot tidak sah |
| invalid_data | null | Gagal audit, protokol berbeda, hitungan tidak konsisten, atau trial rusak |
| insufficient_data | null | Respons benar belum cukup atau metrik wajib belum tersedia |
| scored | integer 1–100 | Referensi konfigurasi tersedia dan prasyarat data terpenuhi |

Status kalibrasi dibaca terlebih dahulu. Jika belum aktif, status skor tetap
uncalibrated; kualitas pengukuran tersedia terpisah dan tidak disembunyikan.
Status scored **bukan bukti instrumen tervalidasi atau peserta siap praktik**.

## Formula dan referensi

    A = n_correct / n_total
    R = clip((rt_slow_ms - rt_correct_median_ms) / (rt_slow_ms - rt_fast_ms), 0, 1)
    O = clip((perclos_high_pct - perclos_pct) / (perclos_high_pct - perclos_low_pct), 0, 1)
    score = round(1 + 99 * (wA*A + wR*R + wO*O))

Pembulatan memakai Python round (ties-to-even). Semua komponen wajib tersedia;
trial invalid teknis menghentikan scoring. Salah/lapse/anticipatory tidak
mendapat kredit pada A, tetapi tidak otomatis dianggap gangguan perangkat.

Konfigurasi: `scoring_config.json`.
Sebelum mengaktifkan, dibutuhkan seluruh field berikut:
- `calibration_id`, `version`: identitas dan versi referensi.
- `calibration_ref`, `protocol_ref`: rujukan dokumen/data kalibrasi dan protokol.
- `protocol`: objek protokol yang persis sama dengan rekaman. Jangan menyalin
  protokol fixture sintetis untuk produksi.
- `rt_fast_ms`, `rt_slow_ms`: batas finite dengan 0 < cepat < lambat.
- `perclos_low_pct`, `perclos_high_pct`: 0 <= rendah < tinggi <= 100.
- `min_correct`: minimum respons benar yang ditentukan dalam protokol kalibrasi.
- `weights`: accuracy/reaction/ocular nonnegatif, jumlah satu. Sepertiga yang
  tersedia di template hanya kandidat; belum merupakan hasil validasi.
- `enabled: true` hanya setelah konfigurasi aktual ditinjau/disetujui.

Tidak ada contoh angka kalibrasi produksi di panduan ini. Angka pada unit test
hanya fixture sintetis untuk membuktikan aritmetika, bukan rekomendasi ambang.

## Tren

- Tersedia setelah 7 sesi unik memenuhi syarat, **termasuk sesi yang sedang dilihat**.
- Angka adalah rerata 5 skor sesi terakhir yang memenuhi syarat, termasuk sesi ini.
- Syarat: NIM sama, non-pengembangan, audit valid, skor tersedia, protokol sesuai,
  dan sidik konfigurasi sama. Sesi masa depan tidak dipakai; sesi lain bertimestamp
  sama dikecualikan. Duplikasi ID sesi terdahulu dikecualikan.
- Tren ini **bukan** selisih terhadap baseline sehat atau label membaik/memburuk.
  Baseline referensi kondisi pribadi dan ambang perubahan bermakna belum tervalidasi.
- Waktu naive dan berzona tidak dicampur karena zona rekaman lama tidak boleh ditebak.

## Histori dan audit

Skor dihitung sebagai **proyeksi retrospektif menggunakan konfigurasi saat dibaca**,
bukan disimpan sebagai skor permanen saat tes. Berkas sesi lama tidak diubah.
Jika konfigurasi berubah, skor pada tampilan/ekspor dapat berubah: referensi
`calibration_id` menyertakan versi dan SHA-256 konfigurasi untuk membedakannya.
Arsipkan konfigurasi bersama CSV jika mengutip hasil dalam laporan.

Complete/list/detail/CSV menggunakan jalur perhitungan yang sama. API lengkap
menyertakan `scoring`, termasuk komponen dan alasan; CSV menyertakan skor, status,
alasan, sidik referensi, skor tren dan jumlah sesi. Metrik mentah tetap tersedia.

## Pengujian yang dijalankan

```powershell
.\.venv\Scripts\python.exe -m unittest test_scoring test_results_api test_score_browser test_results_browser test_session_design -q
node test_score_ui.cjs
node test_results_ui.cjs
```

Verifikasi parent: 41 unittest lulus dan kedua test Node lulus. Browser menguji
skor kosong, skor sintetis, tren, ringkasan operator, fallback server lama, dan
teks aman. API aktual membaca 7 rekaman historis dan mengekspor 7 baris; semua
skor null/uncalibrated sesuai konfigurasi. Hash histori tetap sama. Kamera tidak
aktif selama pengujian. Bukti: `docs/ui/scoring-tests.txt`,
`docs/ui/scoring-real-verification.json`, `docs/ui/score-real-history.png`.
