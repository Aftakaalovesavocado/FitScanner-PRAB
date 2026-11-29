# Riset: Alat Fit-to-Work Berbasis Refleks Mata (Pengganti OSPAT)
Tanggal: 2026-09-11
Status: Riset awal (belum ada kode). Konteks: proyek pengganti OSPAT tanpa melanggar hak cipta, pakai webcam + MediaPipe/YOLO.

---

## 1. Jawaban singkat

Idenya **sudah ada**, di tiga lapis, tapi belum ada yang mengisi celah spesifik yang kamu incar.

| Lapis | Sudah ada? | Contoh | Catatan |
|---|---|---|---|
| Konsep "ukur waktu reaksi visual untuk fit-to-work" | Ya, dan dipatenkan | US9545224B2 "Fitness for work test" (Optalert) | Paten US sudah **expired**, keluarga AU/EP/WO **ceased/withdrawn** |
| Produk komersial okular untuk fit-for-duty | Ya, banyak, mahal | Optalert, SafetyScan, Gaize, OPTOVERA, Smart Eye/AIS | Semua pakai hardware infrared, bukan webcam biasa |
| Open source / riset webcam | Ya, satu yang paling dekat | **OcuTrace** (GPL-3.0, MediaPipe + PsychoPy) | Ini paling mirip idemu dan sudah jalan |
| Gabungan RT terstimulus + metrik okular pasif + scoring baseline personal, untuk konteks alat berat Indonesia | **Belum ada** | - | Ini celahmu |

---

## 2. Temuan paling penting: paten "Fitness for work test"

**US9545224B2 / WO2012061871A1, "Fitness for work test"** (inventor Murray Johns dan Andrew Tucker, priority 2010-11-08).

Isi klaimnya persis idemu:
- Subjek melihat stimulus cahaya singkat, lalu **berkedip secara volunter secepat mungkin**
- Blink latency = interval dari onset stimulus ke mulai menutupnya kelopak
- 30-50 stimulus, interval pseudorandom 1-3 detik
- Sistem menaruh nilai-nilai itu ke algoritma untuk menentukan fitness for duty
- Patennya bahkan menyebut: "This test is equivalent to the more usual manual reaction-time test in which a button is pushed in response to the visual stimulus"

Status legal (per Google Patents, bukan opini hukum):

| Anggota keluarga | Status |
|---|---|
| US9545224B2 | Granted 2017, sekarang **Expired - Fee Related** |
| WO2012061871A1 | **Ceased** |
| EP2637563A4 | **Withdrawn** |
| AU2011326327B2 | **Ceased** |
| JP6066913B2 | **Expired - Fee Related** |

Implikasi: konsep "stimulus singkat, ukur respons mata, jadikan skor fit-for-duty" sudah jadi prior art, tetapi tidak ada lagi yang menegakkan haknya. Ini justru kabar bagus: kamu aman dari tuntutan paten, **tetapi tidak bisa mengklaim konsepnya sebagai novel**.

Yang masih hidup dan harus dihindari:
- **US10586198B2 "Cognitive testing system and method"** (Predictive Safety SRP, active, expiry ~2037). Ini paten di belakang OSPAT. Klaimnya berputar di arsitektur *sistem*: tes alertness + perbandingan ke baseline + datacard/passcode + controller yang mengunci akses ke peralatan (interlock). Kalau kamu bikin "hasil tes UNFIT → alat berat tidak bisa distart", di situ kamu masuk wilayah klaim mereka.
- **Blepharometry / Johns Drowsiness Scale (Optalert)**: rasio amplitude-velocity (AVR) kelopak mata saat menutup, diukur 500 Hz dengan kacamata infrared. Ini metrik yang mereka klaim. Jangan jadikan AVR heartbeat metrik utama.
- **SafetyScan**: "proprietary algorithm" dari tes gerakan mata involunter 30 detik, hasil Pass/Refer. Klaim pemasaran mereka adalah mendeteksi alkohol/narkoba/kelelahan. Menyentuh klaim substansial (alkohol/narkoba) = masuk wilayah regulasi dan paten lain.

---

## 3. SOTA komersial (apa yang sudah di pasar)

| Produk | Prinsip | Hardware | Waktu tes | Output |
|---|---|---|---|---|
| **OSPAT** (Predictive Safety SRP / Romteck, dijual di Indonesia via PT Epta Solusi Indonesia) | Baterai tugas neurobehavioral: reaction time, vigilance, information processing | Kiosk layar+tombol | 60 detik | Skor vs profil historis individu |
| **Optalert** | Blepharometry, JDS 0-10 | Kacamata infrared 500 Hz | Kontinu | Skor kantuk |
| **SafetyScan** | Gerakan mata involunter | Kamera infrared | 30 detik | Pass/Refer |
| **Gaize** | Otomatisasi 7 komponen tes mata protokol DRE (nistagmus, rebound, dll) + ML | Headset VR | 5-6 menit | Ada/tidak tanda impairment |
| **OPTOVERA (Sobereye)** | Pupillary Light Reflex: latency, amplitude, constriction velocity vs baseline sendiri | Handheld IR | ~1 menit | Deviasi dari baseline |
| **Smart Eye / AIS, Seeing Machines** | DMS: tatapan, kantuk, distraksi | Kamera IR kabin | Kontinu | Alert |
| **SmartCap** | EEG headband | Headband | Kontinu | Skor kelelahan |
| **Fatigue Science Readi** | Actigraphy + model SAFTE (bukan okular) | Wearable | Kontinu | Prediksi risiko |

Pola yang kelihatan: **semua pemain serius pakai infrared + sampling rate tinggi**. Webcam RGB biasa tidak ada yang dipakai untuk produk final. Ini petunjuk penting soal batas realistis proyekmu.

Validasi akademik OSPAT sendiri: Jay et al. 2005, *Industrial Health* — performa OSPAT turun signifikan seiring jam terjaga meningkat, sejalan dengan VAS alertness dan PVT (p<.01). Jadi OSPAT memang tervalidasi, bukan sekadar alat komersial.

Konteks lokal: agen OSPAT di Indonesia adalah PT Epta Solusi Indonesia. Sudah dipakai di tambang (mis. Weda Bay Nickel, PTBA). Ada juga skripsi Indonesia berbasis waktu reaksi dengan Arduino (UNRAM 2020, UIN Sunan Kalijaga 2017) dan laporan magang program Fit to Work & Ready to Work (PKTJ). Jadi ruang akademik lokal sudah ada, tapi semuanya berbasis tombol, **belum ada yang berbasis okular dengan webcam**.

---

## 4. SOTA open source

**OcuTrace** (github.com/barisozyurt/OcuTrace, GPL-3.0) adalah yang paling dekat dengan idemu dan sudah jadi:
- MediaPipe FaceLandmarker untuk iris
- Kalibrasi 9 titik, piksel ke derajat visual angle
- Paradigma gap antisaccade (40 trial) dan prosaccade (20 trial)
- Deteksi saccade dengan velocity threshold + fallback displacement
- PsychoPy dengan flip-timed stimulus
- SQLite lokal, dashboard
- Python 3.10, Windows/macOS

Dan yang penting, mereka menulis batasnya sendiri secara jujur:
> "Because it uses a ~30fps consumer webcam (not a 1000Hz clinical eye tracker), latency measurements have a temporal resolution of about ±33 ms. This is suitable for group-level research but coarser than clinical reference values."

Catatan lisensi: OcuTrace **GPL-3.0**. Kalau kamu ambil kodenya, proyekmu wajib GPL juga. Kalau mau kode tertutup, jangan contek kodenya, cukup pakai pendekatannya (paradigma ilmiah tidak bisa di-copyright).

**WebGazer.js**: akurasi sekitar 3-4 derajat / 4,06 cm. Cukup tahu "dia lihat kiri atau kanan", tidak cukup untuk metrik halus.
**FAZE**: akurasi fiksasi 2,4°, presisi 0,47° (PMC11133145).
**Labvanced webcam vs EyeLink 1000**: akurasi 1,4°, presisi 1,1°, korelasi raw sample ~90% di task grid besar (Springer s13428-023-02237-8).

Banyak juga repo `PERCLOS`/drowsiness di GitHub, tapi hampir semua hanya demo skripsi: threshold EAR, alarm, selesai. Tidak ada scoring fit-to-work.

---

## 5. Koreksi teknis: apa yang benar-benar bisa diukur di webcam 30 fps

Ini bagian yang harus kamu terima sebelum mulai coding.

**Saccade peak velocity tidak bisa diukur.** Durasi saccade 30-80 ms. Di 30 fps kamu dapat 1-2 frame. Literatur terbaik yang ada justru bilang peak velocity adalah parameter yang paling sensitif terhadap sleep deprivation (Zils et al. 2005, *SLEEP*: peak velocity turun signifikan di semua task setelah 1 malam tanpa tidur). Artinya metrik paling sensitif justru metrik yang **tidak bisa kamu ukur**. Jangan bangun desain di atas ini.

**Latency saccade di 30 fps terlalu berisik.** ±33 ms resolusi. Zils 2005 juga menemukan latency prosaccade/antisaccade **tidak** memanjang signifikan setelah sleep deprivation; yang memanjang hanya memory-guided saccade. Jadi "lampu nyala, ukur seberapa cepat matanya bergerak" berpotensi jadi tes yang lemah secara sinyal.

**Yang justru aman diukur:**
1. **Reaction time lewat tombol/layar** dengan stimulus yang timing-nya dikontrol software (rAF + performance.now, atau flip-timed). Presisi waktu di sini ditentukan oleh jam komputer, bukan kamera. Ini kuat.
2. **PERCLOS** (>80% kelopak tertutup): blink berlangsung 100-400 ms, jadi 3-12 frame di 30 fps. Terukur. Ini indeks pasif paling tervalidasi untuk kantuk.
3. **Blink rate dan blink duration**: terukur.
4. **Microsleep** (>500 ms tertutup): terukur, sinyalnya besar.
5. **Gaze dispersion / fixation stability**: terukur secara kasar, cukup untuk mendeteksi tatapan yang melayang.
6. **Saccade latency**: hanya sebagai tren, jangan sebagai angka absolut.

**Kesenjangan yang diakui literatur:** PERCLOS bukan marker tunggal yang cukup (Abe 2023, *Sleep Advances*). Review itu secara eksplisit menyarankan integrasi PERCLOS dengan indeks perilaku/fisiologis lain. Jadi multi-indikator bukan pilihan gaya, itu keharusan metodologis.

**Implikasi desain:** tes refleks mata bukan pengganti tes reaksi, tapi **lapisan tambahan**. Kamu tetap butuh respon tombol untuk angka RT yang jujur, lalu MediaPipe jadi kanal kedua untuk metrik pasif. Kalau kamu jadikan pergerakan mata sebagai satu-satunya respon, kamu akan memproduksi angka yang presisinya tidak kamu ketahui, dan itu berbahaya untuk keputusan fit-to-work.

---

## 6. MediaPipe vs YOLO: ada ranjau lisensi

| | MediaPipe FaceLandmarker | Ultralytics YOLO |
|---|---|---|
| Fungsi | 478 landmark + 52 blendshape (eyeBlink, eyeLookIn/Out/Up/Down) | Object detector, bukan facial landmark |
| Lisensi | **Apache-2.0** (model juga) | **AGPL-3.0**, atau beli Enterprise |
| Implikasi | Bebas dipakai komersial, termasuk produk tertutup | Kalau dipakai di produk yang didistribusikan atau dijadikan layanan, kode proyekmu wajib dibuka publik, atau bayar lisensi Enterprise |
| Jalan di web | Ya, JS/WASM + WebGL, real-time | Berat di browser |

Untuk mendeteksi mata, YOLO bukan alat yang tepat: YOLO mendeteksi objek, bukan geometri kelopak dan iris. MediaPipe memberi langsung 10 titik iris (index 468-477) plus blendshape `eyeBlinkLeft`/`eyeBlinkRight` yang siap pakai tanpa training.

Keputusan: **MediaPipe**. YOLO baru relevan kalau nanti kamu mau mendeteksi objek stimulus di dunia nyata (mis. lampu indikator panel alat berat), dan itu pun harus dihitung ulang lisensinya.

Catatan tambahan untuk produk berbasis web: MediaPipe di browser berarti video diproses lokal, tidak dikirim ke server. Untuk konteks fit-to-work, ini poin privasi yang bisa jadi nilai jual, dan sekaligus menghindari kewajiban perlindungan data biometrik.

---

## . Celah yang tersisa (posisi proyekmu)

Tidak ada yang mengisi kombinasi berikut:
1. Berbasis webcam RGB biasa, tanpa infrared, jadi bisa jalan di laptop/tablet yang sudah ada di gerbang shift
2. Stimulus timing presisi software + respon tombol sebagai kanal utama RT
3. Metrik okular pasif (PERCLOS, blink, fixation) sebagai kanal kedua
4. Scoring terhadap baseline personal, bukan norma absolut
5. Konteks alat berat dan tambang Indonesia, output siap dipakai supervisor

Poin 1-4 secara metodologi adalah praktik umum dan tidak bisa di-copyright. Poin 5 adalah keunggulan kontekstual yang tidak dimiliki pemain asing.

---

## 8. Batas klaim yang harus dijaga

Ini bukan nasihat hukum, tapi pagar desain yang mengurangi risiko:
- Jangan pakai metrik AVR kelopak mata (IP Optalert)
- Jangan bikin kontrol interlock alat berat dari hasil tes (klaim US10586198B2)
- Jangan klaim mendeteksi alkohol/narkoba (wilayah SafetyScan/Gaize dan regulasi)
- Jangan tulis "setara OSPAT" di materi publikasi. Tulis "tes skrining kesiapan kerja berbasis okular"
- Selalu nyatakan alat ini alat skrining, bukan alat diagnosis, dan tidak menggantikan pemeriksaan medis
- Cantumkan ketidakpastian pengukuran (±33 ms pada 30 fps) di laporan output. OcuTrace melakukan ini dan itu praktik yang benar

---

## 9. Sumber

Paten dan IP
- US9545224B2 Fitness for work test: https://patents.google.com/patent/US9545224B2/en
- WO2012061871A1 (keluarga PCT): https://patents.google.com/patent/WO2012061871A1/en
- US10586198B2 Cognitive testing system and method: https://patents.google.com/patent/US10586198B2/en
- US6113538A Alertness tester: https://patents.google.com/patent/US6113538A/en
- US9905107B2 Predictive alerts (Accenture): https://patents.google.com/patent/US9905107B2/en

Validasi fatigue
- Jay et al. 2005, OSPAT dan sustained wakefulness: https://pubmed.ncbi.nlm.nih.gov/15732321
- Zils et al. 2005, saccade dan sleep deprivation: https://academic.oup.com/sleep/article-pdf/28/9/1109/13663009/sleep-28-9-1109.pdf
- Abe 2023, PERCLOS review: https://pmc.ncbi.nlm.nih.gov/articles/PMC10108649/
- Stone et al. 2019, oculomotor dan circadian misalignment (NASA): https://pmc.ncbi.nlm.nih.gov/articles/PMC6852126/
- PLR sebagai marker kemampuan kerja: https://pmc.ncbi.nlm.nih.gov/articles/PMC8422642

Webcam eye tracking
- OcuTrace: https://mirket.io/ocutrace dan https://github.com/barisozyurt/OcuTrace
- Webcam vs EyeLink 1000 (Labvanced): https://link.springer.com/article/10.3758/s13428-023-02237-8
- Metodologi webcam eye tracking: https://pmc.ncbi.nlm.nih.gov/articles/PMC11133145/
- WebGazer dan gaze accuracy: https://pmc.ncbi.nlm.nih.gov/articles/PMC11019238

Tools
- MediaPipe Face Landmarker: https://ai.google.dev/edge/mediapipe/solutions/vision/face_landmarker
- Ultralytics license: https://www.ultralytics.com/license

Komersial
- OSPAT di Indonesia (PT Epta Solusi): https://www.eptasolusiindonesia.com/2024/07/26/ospat/
- Optalert JDS: https://optalert.com/ai-instructions
- SafetyScan: https://safetyscan-technologies.com/pages/how-safetyscan-works
- Gaize: https://gaize.com/science
- OPTOVERA: https://www.optovera.com/science
- OSPAT brochure: https://slideshare.net/slideshow/ospat-brochure-2015/52612359

Lokal
- UNRAM 2020, alat uji kelelahan berbasis waktu reaksi Arduino: https://eprints.unram.ac.id/15564/
- UIN Sunan Kalijaga 2017: https://digilib.uin-suka.ac.id/id/eprint/28485/
