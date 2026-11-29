# FIT-SCAN — Rancangan skor gabungan

Status: MESIN SKOR, PROFIL UJI, DAN TAMPILAN SUDAH DIIMPLEMENTASIKAN. Skor eksperimen aktif untuk lima profil uji; angka jalur penelitian tetap dinonaktifkan karena referensi empiris belum tersedia. Belum tervalidasi sebagai penentu kesiapan praktik.
Pembaruan: 27 Oktober 2026.

**Tambahan implementasi eksperimen:** pengguna menyetujui poin gabungan langsung
untuk lima profil uji dengan RT 100–1.500 ms, PERCLOS 0–100 persen, bobot 1/3,
dan minimum 5 jawaban benar. Ini skala teknis uji, bukan referensi empiris.
Konfigurasi eksperimen dipisahkan dari konfigurasi penelitian yang tetap disabled.
Lihat fit_scan/PARAMETER_EKSPERIMEN.md. Angka eksperimen tidak menunggu tujuh sesi;
progres profil tujuh kali terpisah dari baseline dan tren penelitian.

## Konfirmasi pengguna

- Pengguna melaporkan keseluruhan alur sistem berjalan lancar tanpa kendala yang ditemukan. Ini merupakan umpan balik integrasi/pemakaian, bukan validasi akurasi instrumen.
- Output yang diinginkan: nilai 1–100 untuk peserta dan ringkasan/kesimpulan untuk admin.
- Dipilih dua keluaran terpisah: performa sesi langsung dan tren personal setelah baseline tersedia.
- Pengguna menginginkan skor gabungan ketepatan, kecepatan, dan mata; tidak memilih implementasi skor ketepatan saja.
- Pada 21 Oktober 2026 pengguna menyetujui struktur rumus gabungan A/R/O ke skala 1–100. Persetujuan ini tidak otomatis mengunci nilai bobot, referensi normalisasi, atau ambang kesimpulan.

## Usulan komponen (belum dikunci)

1. Ketepatan A: jumlah respons benar dan lolos kriteria waktu / jumlah seluruh trial terjadwal yang lengkap. Salah, lapse, dan anticipatory tidak mendapat kredit. Trial rusak secara teknis menyebabkan skor tidak tersedia, bukan menurunkan skor peserta.
2. Kecepatan R: median RT respons benar yang lolos pemeriksaan timing. Lebih cepat tidak otomatis lebih baik jika jumlah respons benar tidak cukup. Batas jumlah respons benar minimum belum ditentukan; harus ada gate agar median dari sedikit respons tidak memberi skor semu.
3. Okular O: estimasi PERCLOS sebagai kandidat tunggal komponen mata. Blink rate/duration dan closure tetap diagnostik terpisah, bukan penalti tambahan untuk fenomena yang tumpang tindih. Validitas PERCLOS terhadap referensi independen masih perlu diuji.
4. KSS, tidur, kafein: konteks admin, belum dimasukkan ke skor objektif.

## Struktur matematika yang disetujui

Normalisasikan A, R, O menjadi 0–1 dengan arah konsisten (lebih tinggi = performa relatif lebih baik).

    skor = round(1 + 99 * (wA*A + wR*R + wO*O))
    wA, wR, wO >= 0
    wA + wR + wO = 1

Rentang 1–100 adalah skala tampilan, bukan persentase sehat/siap, akurasi alat, atau probabilitas aman.
Struktur formula disetujui dan diimplementasikan di fit_scan/scoring.py. Konfigurasi default enabled=false dan referensi null: hasil produksi menampilkan status belum terkalibrasi, bukan angka tebakan. Panduan implementasi: fit_scan/SKOR_DAN_KALIBRASI.md.

- A dapat memakai proporsi respons benar secara langsung.
- R dan O memerlukan referensi normalisasi yang terdokumentasi. Batas teknis anticipatory/lapse bukan otomatis norma fisiologis.
- Sebelum baseline pribadi ada, skor langsung memerlukan referensi populasi/pilot yang sama untuk peserta dan protokol/perangkat yang sebanding.
- Sesudah baseline pribadi tersedia, pertahankan referensi skor sesi agar skala tidak berubah diam-diam. Gunakan baseline pribadi untuk interpretasi perubahan/tren.
- Bobot sama besar dapat menjadi pembanding eksploratif; bukan bukti kontribusi setara atau bobot optimal. Bobot dan ambang belum dipilih.
- Satu kanal invalid: jangan isi nol, jangan bagikan ulang bobot otomatis. Tampilkan metrik yang tersedia dan skor gabungan tidak tersedia beserta alasan.
- Skor tinggi tidak boleh menutupi catatan kualitas atau sinyal yang perlu ditinjau. Kesimpulan admin tidak hanya fungsi dari skor gabungan.

## Normalisasi yang diimplementasikan; nilai referensi dan bobot produksi belum dikunci

Mesin memakai normalisasi linear terbatas untuk kemudahan audit. Ini pilihan desain, bukan model fisiologi tervalidasi. Parameter fixture pengujian tidak digunakan sebagai parameter produksi.

    A = n_correct / n_total
    R = clip((RT_lambat - RT_median_benar) / (RT_lambat - RT_cepat), 0, 1)
    O = clip((P_tinggi - PERCLOS) / (P_tinggi - P_rendah), 0, 1)

- RT_lambat harus lebih besar daripada RT_cepat; P_tinggi harus lebih besar daripada P_rendah. Referensi harus finite; penyebut nol tidak boleh diberi default skor.
- Semua referensi diambil dari prosedur kalibrasi/pilot yang ditetapkan dan disimpan dalam versi parameter. Angka cepat/lambat/rendah/tinggi bukan batas aman/tidak aman.
- Referensi tidak dihitung ulang dari sesi yang sedang dinilai; nilai mentah di luar rentang tetap dicatat walaupun komponen dijepit ke 0/1.
- Kandidat pembanding awal: wA = wR = wO = 1/3. Ini pilihan awal eksploratif tanpa mengasumsikan satu komponen lebih penting, bukan bobot optimal. Bobot numerik sama tidak menjamin pengaruh statistik sama karena sebaran/korelasi komponen berbeda.
- Sebelum skor dipakai operasional, periksa distribusi, efek plafon/lantai, reliabilitas dan sensitivitas terhadap pilihan referensi/bobot. RT dan ketepatan berasal dari tugas yang sama, sehingga tidak dianggap bukti independen.
- Struktur dapat diuji memakai fixture sintetis; nilai fixture tidak boleh dijadikan parameter produksi.

## Tren yang diimplementasikan dan batas baseline

- Kesepakatan historis: minimum 7 sesi, tren 5 sesi terakhir; ini aturan awal proyek, bukan ambang validitas ilmiah yang terbukti.
- Implementasi: rata-rata 5 skor sesi terakhir yang memenuhi syarat, termasuk sesi saat ini, setelah terkumpul minimum 7 sesi dalam protokol dan sidik konfigurasi yang sama. Sesi masa depan tidak digunakan.
- Angka tren adalah ringkasan historis, bukan perbandingan terhadap baseline sehat. Label perubahan terhadap baseline belum dibuat.
- Kandidat baseline: 7 sesi awal eligible, dengan kriteria kondisi referensi yang ditetapkan sebelum pengumpulan; tidak otomatis mengambil 7 sesi sembarang.
- Hindari sesi target masuk ke baseline pembandingnya. Definisi kapan label perubahan mulai muncul, penanganan overlap awal, jarak antar-sesi, familiarisasi, dan masa kedaluwarsa baseline belum dikunci.
- Data development/TEST dan sesi invalid tidak masuk baseline penelitian.
- Skor tren diperbarui setelah sesi, tetapi bukan skor sesi itu saja.

## Tampilan dan interpretasi

Peserta: skor sesi, skor tren jika tersedia, keterangan baseline, dan catatan bahwa skor bukan keputusan izin praktik.
Admin saat ini: skor yang sama, komponen jika tersedia, kualitas teknis, referensi/versi perhitungan, jumlah sesi tren, dan alasan status. Identitas sesi pembentuk baseline serta perubahan terhadap baseline belum diimplementasikan.
Keputusan dosen/admin tetap terpisah dari interpretasi otomatis; modul penyimpanan keputusan manusia belum dibuat. Tidak ada cutoff FIT/UNFIT otomatis yang disetujui.
Dashboard saat ini belum autentikasi; memisahkan tampilan peserta/admin tidak dengan sendirinya membatasi akses.

## Pertanyaan metode yang harus diselesaikan

1. Referensi normalisasi RT/PERCLOS dan cara memperoleh data pilotnya.
2. Bobot komponen serta uji sensitivitas terhadap perubahan bobot.
3. Gate jumlah respons benar, kualitas okular, dan protokol pembentukan baseline.
4. Ambang perubahan bermakna untuk admin; jangan menentukannya hanya dari angka bulat pada skala tampilan.
5. Validasi terpisah: ketepatan pengukuran, reliabilitas ulang, dan kemampuan membedakan kondisi. Simulasi/unit test tidak menggantikan validasi manusia.
