# FIT-SCAN — parameter skor eksperimen untuk lima profil uji

Disetujui pengguna dan dipasang: 27 Oktober 2026.

## Keputusan pengguna

Pengguna meminta poin langsung, bukan baru setelah tujuh tes, dan lima profil:
P01, P02, P03, P04, P05. Pengguna memilih tetap memakai gabungan
ketepatan/kecepatan/mata dan menyetujui parameter berikut melalui konfirmasi.
Persetujuan parameter eksperimen **bukan kalibrasi empiris atau validasi instrumen**.

## Pemisahan konfigurasi

- `experimental_scoring_config.json`: aktif hanya untuk ID `TEST-P01`,
  `TEST-P02`, `TEST-P03`, `TEST-P04`, `TEST-P05`.
- `scoring_config.json`: konfigurasi penelitian, tetap disabled dan referensi null.
- ID manual lain, termasuk TEST7 dan NIM lama, tidak otomatis memakai skala uji ini.
- Memilih profil tidak memindahkan sesi lama dari TEST7/NIM lain ke profil tersebut.
- Ini profil lokal untuk identitas pencatatan, bukan akun dengan autentikasi.

## Parameter yang disetujui

| Parameter | Nilai | Dasar dan batas interpretasi |
|---|---|---|
| RT cepat | 100 ms | Batas anticipatory pada protokol Tes A, bukan norma fisiologis |
| RT lambat | 1.500 ms | Batas lapse pada protokol Tes A, bukan ambang kelelahan |
| PERCLOS rendah/tinggi | 0 / 100 persen | Rentang matematis persentase, bukan cutoff kantuk |
| Bobot A/R/O | 1/3 masing-masing | Model pembanding sederhana yang disetujui, belum optimal |
| Jawaban benar minimum | 5 | Gate eksperimen; belum membuktikan stabilitas median |
| Sesi lengkap | 20 trial | Sesuai protokol halaman sesi; trial rusak teknis menolak skor |

    A = n_correct / n_total
    R = clip((1500 - median_RT_benar_ms) / (1500 - 100), 0, 1)
    O = clip(1 - PERCLOS_pct / 100, 0, 1)
    skor = round(1 + 99 * (A + R + O) / 3)

Pembulatan mengikuti Python round (ties-to-even). Parameter normalisasi bukan
perintah untuk mengubah timing atau batas pengelompokan respons Tes A.

Contoh aritmetika sintetis (BUKAN hasil salah satu peserta): 18 benar dari 20,
median RT benar 600 ms, PERCLOS 6 persen menghasilkan komponen A=0,9,
R=0,642857..., O=0,94 dan skor **83**. Contoh dihitung dengan mesin scoring.

## Kapan angka muncul?

Sejak **sesi pertama** yang memenuhi semua syarat:
- memilih salah satu profil/ID uji di atas;
- data akuisisi lolos audit teknis;
- seluruh trial sesuai jumlah protokol, tidak ada trial rusak teknis;
- minimal 5 jawaban benar yang memenuhi kriteria timing;
- median RT benar dan PERCLOS tersedia serta valid;
- protokol sesuai referensi eksperimen, termasuk durasi pasif dan latensi tombol.

Skor menggunakan status API `scored` dengan `mode: experimental`; status scored
berarti perhitungan tersedia, bukan penelitian sudah terkalibrasi. Label yang
harus tampil adalah **Skor eksperimen — belum tervalidasi**. Kekurangan data tetap
menghasilkan angka kosong beserta alasan; komponen tidak diisi nol atau dibagi
ulang bobotnya. Sidik parameter tetap ikut API/CSV untuk audit.

Perbandingan protokol menerima representasi angka JSON yang setara (1 dan 1.0)
tetapi bukan true sebagai pengganti 1. Pergantian nilai parameter protokol tetap
ditolak, agar perubahan perangkat/timing tidak diam-diam memakai referensi lama.

## Hubungan dengan tujuh sesi

- Skor sesi tidak menunggu 7 kali.
- Progres profil menghitung sesi tersimpan dan sesi lolos audit teknis secara
  terpisah. Data uji tidak otomatis menjadi baseline penelitian.
- Tren penelitian tetap mengecualikan data pengembangan, termasuk lima profil ini.
  Menuntaskan 7 tes uji bukan bukti baseline sehat, bukan validasi, dan tidak
  otomatis mengubah label menjadi terkalibrasi.

## Batas dan audit

PERCLOS pada rentang penuh bisa kurang sensitif terhadap perubahan kecil;
komponen dengan performa tinggi dapat mengimbangi komponen rendah pada rerata
tertimbang. Karena itu, angka tinggi tidak menyatakan aman atau bebas kantuk.
Metrik mentah dan kualitas akuisisi tetap harus dilihat. Tidak ada label FIT/UNFIT.

Skor merupakan proyeksi retrospektif dengan parameter saat dibaca. Jika parameter
berubah, skor historis yang ditampilkan dapat berubah; berkas mentah tidak diubah.
Arsipkan konfigurasi dan ekspor bersama bila dipakai dalam laporan.

## Pengujian mesin

`test_experimental_scoring.py` menguji skor sejak sesi pertama, cakupan lima ID,
pemisahan dari konfigurasi penelitian, gate jumlah benar, trial tidak lengkap,
protokol, konfigurasi rusak/dinonaktifkan, dan arah perubahan angka. Fixture
sintetis disimpan hanya di direktori sementara; tidak membuat sesi peserta nyata.
Unit test membuktikan perilaku software, bukan akurasi pengukuran manusia.

Integrasi final: 64 unittest gabungan lulus, termasuk alur browser nyata dengan
capture tiruan yang membuktikan skor muncul pada sesi pertama dan progres profil
bertambah. Pemeriksaan read-only atas histori asli membaca 9 sesi/9 baris CSV,
tanpa mengubah hash 28 berkas di runs. Kelima profil masih 0/7; tidak ada sesi
contoh yang dipasang sebagai hasil peserta. Bukti di docs/ui/.
