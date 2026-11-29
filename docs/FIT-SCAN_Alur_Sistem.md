# Alur Sistem: FIT-SCAN (nama kerja)

> **Status audit 1 November 2026: rancangan awal, perlu revisi.** Dokumen ini
> masih memuat 40 trial dan Tes B, sementara implementasi aktif memakai
> 20 trial dan Tes B ditunda (D64). Jangan jadikan durasi, baseline, atau stack
> di bawah sebagai spesifikasi runtime terbaru. Isi historis dipertahankan.
> Rujuk `STATUS_BERKAS.md`, `FIT-SCAN_Progress_Diskusi.md`, dan kode `fit_scan/`.
Skrining kesiapan kerja berbasis okular, webcam RGB, tanpa infrared.
Dokumen ini turunan dari `FIT-SCAN_Riset_Eye_Reflex_OSPAT.md`.

---

## 0. Prinsip arsitektur yang menentukan segalanya

Ada satu keputusan di awal yang menentukan seluruh alur, dan ini yang paling sering salah di proyek sejenis:

**Dua kanal pengukuran yang terpisah secara sengaja.**

| | Kanal 1: Respons | Kanal 2: Pasif |
|---|---|---|
| Sumber | Tombol/klik/tap | Kamera |
| Yang diukur | Waktu reaksi, akurasi, error | PERCLOS, blink rate, blink duration, microsleep, fixation stability |
| Presisi waktu | Milidetik, ditentukan jam komputer | ±33 ms, ditentukan fps kamera |
| Peran | Angka utama | Konteks dan validasi |
| Kalau gagal | Tidak ada tes | Turunkan confidence, tes tetap jalan |

Kanal kamera **tidak boleh** jadi sumber angka waktu reaksi. Kalau digabung, kamu mencemari angka milidetik dengan noise 33 ms. Pemisahan ini yang membuat tesnya bisa dipertanggungjawabkan.

**Jalur waktu (timing path) wajib independen dari render.** Stimulus dijadwalkan dengan `performance.now()` di dalam `requestAnimationFrame`, dan timestamp onset dicatat tepat setelah frame ter-flip. Kalau pakai `setTimeout` untuk menandai onset, kamu menambahkan jitter belasan sampai puluhan milidetik yang tidak pernah kamu ketahui.

---

## A. Alur makro: satu siklus shift

```
[Sekali seumur pemakaian]
Enrollment
  ID pekerja + data dasar (shift, jenis unit, jam kerja ke-)
  Sesi kalibrasi awal 3x di hari berbeda, kondisi normal
      -> simpan sebagai baseline awal
      |
      v
[Setiap kali masuk shift, ~90 detik]
  GATE
    1. Cek kesiapan teknis (kamera, pencahayaan, posisi wajah)
    2. Skrining pra-tes (subjektif + kontrol)
    3. Tes A: Reaction Time terstimulus       (40 trial, ~30 detik)
    4. Tes B: Vigilance / divided attention   (60 detik)
    5. Segmen pasif: restabilisasi okular     (30 detik, tanpa tugas)
    6. Agregasi + scoring vs baseline personal
    7. Keluaran: FIT / CONDITIONAL / UNFIT + confidence + penjelasan
    8. Sinkron ke dashboard supervisor
      |
      v
[Setiap 7-14 shift]
  Update baseline personal (rolling average, hanya dari sesi berlabel normal)
      |
      v
[Setiap ~60 shift]
  Review: deteksi drift, cek apakah baseline masih representatif
```

Total ~90 detik. OSPAT 60 detik. Selisihnya wajar karena kamu menambah segmen pasif yang tidak ada di OSPAT.

---

## B. Alur detail per tahap

### B0. GATE, cek kesiapan teknis (10 detik, sebelum tes dianggap mulai)

Ini bukan formalitas. Kalau kamera atau pencahayaan jelek, semua angka setelahnya tidak berarti.

| Cek | Metode | Aksi kalau gagal |
|---|---|---|
| Kamera ada dan jalan | `getUserMedia`, baca resolusi dan fps aktual | Blok, minta izin atau ganti perangkat |
| Fps aktual | Hitung fps dari selisih timestamp frame selama 2 detik | Kalau < 24 fps: tandai sesi "confidence rendah" |
| Wajah terdeteksi | MediaPipe FaceLandmarker confidence | Minta posisikan wajah |
| Ukuran wajah di frame | Rasio bounding box ke tinggi frame | Minta maju atau mundur |
| Pencahayaan | Mean luma area wajah, plus cek clipping (piksel jenuh) | Minta tambah cahaya atau hindari backlight |
| Mata bisa dilacak | Deteksi landmark iris (index 468-477) stabil selama 1 detik | Kalau gagal: aktifkan mode fallback EAR-only |
| Refleksi kacamata | Cek apakah landmark iris jitter ekstrem atau hilang intermiten | Sarankan lepas kacamata antirefleksi berat, atau fallback |
| Kalibrasi | 5 titik (bukan 9, cukup untuk pemetaan kasar) | Ulang kalau error di atas ambang |

Semua hasil cek ini disimpan sebagai **metadata kualitas sesi**, dan ikut mempengaruhi nilai confidence di akhir. Ini yang membedakan alat serius dari demo.

### B1. Skrining pra-tes (15 detik)

Tiga hal, singkat:

1. **Karolinska Sleepiness Scale** (1 pertanyaan, skala 1-9). Ini instrumen tervalidasi dan tidak berhak cipta untuk penggunaan penelitian. Fungsinya: pembanding independen terhadap hasil okular. Kalau KSS bilang 8 (sangat ngantuk) tapi sistem bilang FIT, ada yang salah dan itu harus terlihat.
2. **Kontrol kondisi**: jam tidur malam sebelumnya, konsumsi obat, alkohol, kafein. Ini bukan untuk menghakimi, tapi untuk *label* sesi. Sesi yang dilabeli "kurang tidur 4 jam" atau "habis minum obat flu" tidak boleh masuk ke perhitungan baseline.
3. **Instruksi + trial latihan**: 3 trial contoh supaya pekerja paham, dan supaya efek belajar awal terbuang di sini bukan di data.

### B2. Tes A, Reaction Time terstimulus (~40 trial, ~30 detik)

Ini pengganti "lampu F1" yang kamu maksud. Bentuknya choice reaction time, bukan simple RT.

**Struktur satu trial:**
```
1. Fixation (jeda acak 1.0 sampai 3.5 detik, terdistribusi, bukan uniform)
   layar menampilkan titik fiksasi
2. Onset stimulus
   - satu lampu menyala, satu warna dari himpunan 3-4 warna
   - posisi: satu dari 4 sampai 6 lokasi tetap (kiri, kanan, atas, bawah)
   - timestamp onset dicatat di dalam rAF
3. Respons
   - pekerja menekan tombol yang dipetakan ke WARNA (bukan posisi)
   - atau tap zona di layar sentuh
4. Umpan balik
   - benar: diam saja (hindari efek reward)
   - salah: indikator kecil, dicatat sebagai error
   - tidak ada respons dalam 1500 ms: lapse, lanjut
5. Inter-trial interval acak
```

**Kenapa respons dipetakan ke warna, bukan posisi?** Kalau dipetakan ke posisi, pekerja bisa merespons lokasi tanpa membaca warna, dan tesnya jadi refleks spasial murni. Memetakan ke warna memaksa pemrosesan informasi, dan itu yang sensitif ke fatigue. Ini juga yang membedakan dari simple RT.

**Kenapa tidak pakai mata sebagai respons di sini?** Karena angka waktu reaksinya jadi bergantung pada kamera. Gaze boleh dipakai untuk hal lain: **verifikasi kepatuhan**. Sebelum stimulus muncul, cek apakah gaze ada di sekitar titik fiksasi. Kalau pekerja menoleh ke arah lain, trial itu ditandai invalid. Ini memakai kamera tanpa mengorbankan presisi angka.

**Metrik yang keluar:**

| Metrik | Definisi | Kenapa penting |
|---|---|---|
| Median RT | Median dari trial benar | Robust terhadap outlier |
| RT variability | IQR atau SD | **Ini metrik paling sensitif ke fatigue**, lebih dari RT rata-rata |
| Lapse count | Trial dengan RT > 500 ms | Ukuran microsleep perilaku |
| Error rate | Respons salah | Kontrol impulsif |
| Antisipasi | RT < 100 ms | Menandai tebak-tebakan, harus dibuang |

Catatan penting: **variabilitas RT biasanya bergerak lebih awal dan lebih kuat daripada RT rata-rata** saat orang lelah. Kalau kamu hanya lapor "RT rata-rata 320 ms", kamu membuang sinyal terbaikmu.

### B3. Tes B, Vigilance / divided attention (~60 detik)

Ini pengganti bagian "baterai tugas neurobehavioral" OSPAT, tapi bentuknya beda supaya tidak meniru.

**Struktur:**
- Satu aliran stimulus berjalan terus, interval 1 sampai 4 detik
- Ada objek target dan objek distractor, dibedakan oleh atribut (bentuk atau warna)
- Instruksi: **hanya** respons untuk target. Distractor harus diabaikan
- Trial jarang (target muncul ~25% dari waktu) supaya beban vigilansinya nyata
- Sesekali ada stimulus "hold" yang butuh respons tertahan

**Kenapa Go/No-Go, bukan sekadar deteksi?** Karena mengukur inhibisi, bukan cuma kewaspadaan. Kemampuan menahan respons salah adalah komponen keselamatan kerja yang nyata, dan itu juga yang menurun saat lelah.

**Metrik:** akurasi target (hit rate), false alarm rate, median RT untuk target benar, dan laju penurunan performa dari kuartal pertama ke kuartal terakhir sesi.

**Laju penurunan ini penting.** Performa seseorang bisa normal di awal lalu jatuh. Rata-rata seluruh sesi akan menyembunyikan itu. Jadi hitung slope, bukan hanya mean.

### B4. Segmen pasif (~30 detik)

Tanpa tugas. Pekerja diminta rileks melihat layar. Kamera merekam terus.

**Metrik:**

| Metrik | Cara hitung | Ambang acuan |
|---|---|---|
| PERCLOS | Persentase waktu kelopak >80% tertutup, jendela 60 detik | Literatur umum sekitar 0.15 sebagai indikasi kantuk |
| Blink rate | Blink per menit | Normal 10-20; pola berubah dengan kantuk dan beban kognitif |
| Blink duration | Durasi rata-rata penutupan | Memanjang saat lelah |
| Microsleep | Episode tertutup > 500 ms | Satu episode saja sudah sinyal kuat |
| Fixation stability | Dispersi gaze dalam jendela tetap | Naik saat atensi melayang |
| Head pose stability | Variasi yaw/pitch | Menandai gelisah atau mengantuk |

PERCLOS dari MediaPipe blendshape `eyeBlinkLeft`/`eyeBlinkRight`, atau dari EAR (Eye Aspect Ratio) yang dihitung dari landmark kelopak. Pakai keduanya dan cek kesepakatannya, karena blendshape lebih tahan terhadap variasi bentuk mata sementara EAR lebih murah.

**Kenapa segmen ini harus terpisah, bukan direkam selama tes A dan B?** Karena selama tes berjalan, orang memusatkan perhatian, jadi matanya justru terjaga. Kantuk paling jelas muncul saat tidak ada yang harus dikerjakan. Kalau kamu ukur PERCLOS saat tes aktif, kamu mengukur hal yang salah.

### B5. Agregasi dan scoring

**Langkah 1, bersihkan.** Buang trial antisipasi (RT < 100 ms), trial dengan gaze di luar area fiksasi, dan trial selama gangguan teknis terdeteksi.

**Langkah 2, ubah jadi skor domain.** Jangan langsung gabung mentah. Kelompokkan jadi 4 domain:

| Domain | Sumber | Contoh isi |
|---|---|---|
| Kecepatan respons | Tes A | Median RT |
| Konsistensi | Tes A + B | Variabilitas RT, slope penurunan |
| Inhibisi dan atensi | Tes B | False alarm rate, hit rate |
| Kewaspadaan okular | Segmen pasif | PERCLOS, blink rate, microsleep |

**Langkah 3, bandingkan ke baseline personal.** Untuk setiap domain, hitung deviasi dari baseline dalam satuan SD personal, bukan persen. Ini yang membuat alatnya adil lintas individu. Orang yang memang dasarnya lambat tidak dihukum dua kali.

Baseline personal:
- Dibentuk dari minimal 3 sesi, idealnya 7 sampai 14 sesi terakhir
- Hanya dari sesi berlabel kondisi normal
- Rolling window, sesi lama keluar
- Sesi dengan confidence rendah tidak masuk

**Langkah 4, klasifikasi.**

```
FIT          : semua domain dalam rentang normal personal
CONDITIONAL  : satu domain menyimpang > 1.5 SD, atau
               ada microsleep tunggal, atau
               kondisi self-report menandai risiko
UNFIT        : dua atau lebih domain menyimpang > 2 SD, atau
               ada microsleep berulang, atau
               deviasi > 3 SD di domain kecepatan atau inhibisi
```

Angka ini **harus dituning lewat data**, bukan ditetapkan sekali. Nilai di atas adalah titik awal yang wajar untuk diuji sensitivitasnya.

**Langkah 5, confidence.** Ini yang sering dilupakan. Sesi dengan fps rendah, pencahayaan buruk, atau pelacakan iris intermiten tidak boleh menghasilkan keputusan yang sama tegasnya dengan sesi bersih.

```
confidence = f(kualitas teknis, kelengkapan data, kesepakatan antar-indikator)
```

Kalau KSS bilang 8 tapi semua metrik okular bilang normal, dan confidence rendah, keluaran yang benar bukan "FIT", tapi "validitas diragukan, ulangi tes".

### B6. Keluaran

Untuk pekerja: satu layar sederhana, FIT/CONDITIONAL/UNFIT, tanpa angka mentah yang bisa bikin cemas atau bisa digaming.

Untuk supervisor, lewat dashboard:
- Status per pekerja per shift
- Tren personal (grafik per domain, spanning beberapa minggu)
- Sesi dengan confidence rendah ditandai, tidak disembunyikan
- Rekomendasi tindakan untuk CONDITIONAL (istirahat, ulangi tes, pindah tugas ringan)

**Penting: jangan bikin interlock.** Hasil UNFIT tidak boleh otomatis mematikan alat berat. Itu (a) masuk wilayah klaim paten US10586198B2, dan (b) secara praktis buruk, karena keputusan manusia harus tetap ada di loop. Output-nya *rekomendasi ke supervisor*, bukan *perintah ke mesin*.

---

## C. Alur data dan deployment

**Bentuk:** aplikasi web. Satu halaman, jalan di browser, MediaPipe WASM.

Alasannya bukan gaya, tapi operasional: gerbang shift punya laptop atau tablet yang sudah ada, dan kamu tidak bisa minta instalasi Python di sana. Buka browser, langsung jalan.

```
[Laptop/tablet di gerbang]
  Browser -> kamera (video TIDAK pernah keluar dari perangkat)
  MediaPipe FaceLandmarker (WASM/WebGL) -> landmark + blendshape
  Logika tes (JS) -> trial, timing, respons
  Agregasi lokal -> skor domain + confidence
       |
       | hanya angka, bukan video
       v
[Backend: FastAPI]
  Simpan sesi, hitung baseline, kelola klasifikasi
  Auth supervisor + pekerja (ID, bukan wajah)
       |
       v
[Database]
  PostgreSQL/SQLite: tabel sesi, trial, baseline, audit
       |
       v
[Dashboard supervisor]
  Status gerbang, tren, riwayat
       |
       v
[Notifikasi]
  Reuse pola pipeline yang sudah ada: webhook ke WhatsApp untuk CONDITIONAL/UNFIT
```

**Poin privasi yang jadi nilai jual sekaligus pengurang risiko:**
Video diproses lokal dan tidak dikirim ke server. Yang naik ke backend hanya angka dan metadata kualitas. Database tidak menyimpan wajah atau template biometrik. Ini menghindari kewajiban berat seputar data biometrik, dan bisa kamu tonjolkan sebagai keunggulan.

---

## D. Urutan pembangunan

**Fase 0, validasi sinyal (3 sampai 5 hari). Ini jangan dilewati.**
Bikin skrip Python kecil saja, tidak usah web. Rekam wajah sendiri 2 menit, hitung PERCLOS dan blink rate. Ukur dua kondisi: setelah tidur cukup, dan setelah kurang tidur. Kalau metriknya bergerak jelas, lanjut. Kalau tidak bergerak, kamu baru saja menghemat satu bulan. Dokumentasikan sebagai catatan metodologi.

**Fase 1, Tes A saja di web (1 sampai 2 minggu).**
Kamera, MediaPipe, timing stimulus, capture respons, logging. Belum ada scoring. Target: uji sendiri 20 kali, lihat distribusi RT-nya masuk akal.

**Fase 2, Tes B + agregasi (1 minggu).**
Go/No-Go, buang trial invalid, hitung domain.

**Fase 3, segmen pasif + scoring (1 minggu).**
PERCLOS, blink, microsleep, klasifikasi, confidence.

**Fase 4, validasi dan pelaporan (2 minggu).**
Uji konvergensi vs KSS. Uji test-retest. Tulis batas dan ketidakpastian.

**Fase 5, integrasi (opsional).**
Dashboard supervisor, notifikasi.

---

## E. Hal yang harus dijaga sepanjang pembangunan

1. **Jangan klaim presisi milidetik dari kamera.** Cantumkan ±33 ms di setiap laporan output.
2. **Jangan jadikan mata satu-satunya sumber.** Kanal tombol adalah tulang punggung.
3. **Jangan pakai AVR kelopak mata** sebagai metrik inti (IP Optalert).
4. **Jangan bikin interlock alat berat** (klaim US10586198B2).
5. **Jangan klaim deteksi alkohol/narkoba.** Ini skrining kesiapan kerja, bukan tes impairment.
6. **Selalu nyatakan ini alat skrining, bukan diagnosis.**
7. **Jangan tulis "setara OSPAT"** di materi publikasi.

---

## F. Pertanyaan yang masih perlu kamu putuskan

1. Proyek ini untuk apa? Skripsi, lomba, magang, atau produk internal. Ini mengubah Fase 0 dan Fase 4 secara drastis.
2. Berapa banyak pekerja yang bisa jadi subjek? Butuh minimal 3 sesi per orang untuk baseline, idealnya 10 orang ke atas untuk threshold populasional.
3. Perangkat di gerbang shift apa? Laptop dengan webcam bawaan, tablet, atau ada kiosk. Ini menentukan resolusi dan fps yang realistis.
4. Apakah ada akses ke pekerja shift malam? Karena di situlah sinyal fatigue paling kuat, dan di situ validasi paling meyakinkan.
