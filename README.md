# FIT-SCAN — skrining kesiapan kerja berbasis okular

Prototipe alat uji kesiapan kerja memakai webcam RGB biasa (tanpa infrared). Proyek Rekayasa Alat Berat, Politeknik Astra, 2026.

Peserta mengerjakan tes reaksi berbasis warna tombol, sementara kamera membaca sinyal okular seperti PERCLOS, laju kedip, dan durasi kedip. Dua kanal itu sengaja dipisah: kanal respons memberi angka dalam milidetik, kanal pasif memberi angka dengan presisi terbatas fps kamera.

## Publikasi bertahap

Repositori ini dibuka sepotong-sepotong supaya tiap bagian yang tampil sudah punya uji yang lulus.

| Tahap | Isi | Status |
|---|---|---|
| 1 | Mesin skor, konfigurasi, statistik tes, dokumen rancangan | terbit |
| 2 | Akuisisi kamera, analisis okular, pipeline | terbit; uji tanpa kamera |
| 3 | Antarmuka kios, penyimpanan hasil, panduan pemasangan lokal | terbit |

Dokumen di `docs/` sengaja dibiarkan memuat catatan auditnya sendiri. Beberapa rancangan awal sudah tidak berlaku dan ditandai di bagian atas berkas, jadi jangan membaca dokumen tanpa membaca penandanya.

## Menjalankan uji tahap 1

```bash
cd code
python -m pip install numpy
python -m unittest test_scoring test_experimental_scoring
```

Hasil yang diharapkan: 20 uji lulus. Bagian ini tidak butuh kamera, model, maupun data peserta.

## Menjalankan uji tahap 2

Dari folder `code/`, siapkan NumPy dan OpenCV untuk uji waktu tangkapan. Kamera fisik tidak diperlukan:

```bash
python -m pip install numpy opencv-python
python analyzer.py --selftest
python -m unittest test_frame_timing
python test_robustness.py
```

`capture.py` mengambil landmark wajah, `analyzer.py` menghitung metrik kedip dan PERCLOS, sedangkan `pipeline.py` memeriksa kualitas tangkapan sebelum hasil ditafsirkan. Uji di atas menggunakan masukan sintetis: tujuannya memeriksa hitungan dan perilaku saat sinyal terganggu, bukan mengukur akurasi pada peserta. Akuisisi langsung memerlukan kamera, OpenCV, MediaPipe, dan `face_landmarker.task`; berkas model dan rekaman peserta tidak disertakan.

## Menjalankan kios lokal (tahap 3)

Dari `code/`, gunakan lingkungan Python tahap 2. Pada salinan baru, buat satu profil demonstrasi fiktif (perintah ini menolak menimpa registri yang sudah ada):

```bash
python -c "import json; json.dump({'participants':[{'participant_id':'TEST-P01','participant_name':'Demo 01'}]},open('participants.json','x',encoding='utf-8'))"
python kiosk.py --host 127.0.0.1 --port 8765 --no-show --no-warmup --serve-only
```

Buka `http://127.0.0.1:8765/` untuk kios dan `/results` untuk riwayat. Pada salinan baru riwayat kosong; hasil sesi disimpan lokal di `code/runs/`. Hentikan dengan Ctrl+C. Menampilkan kios tidak menguji kamera. Jalankan `python -m unittest test_results_api test_session_locking` untuk menguji hasil dan kepemilikan sesi tanpa peserta nyata.

Mode panel fisik (`kiosk_panel.py`) terpisah dari demo ini. Mode itu membutuhkan Raspberry Pi, kamera yang sesuai, panel GPIO, reader, serta registri kartu lokal. Tentukan jalur reader Linux melalui `FITSCAN_RFID_DEVICE`; jangan unggah registri maupun hasil sesi. Paket ini bukan image Raspberry Pi siap pasang. Font Poppins disertai lisensinya sendiri di `code/static/fonts/poppins/OFL.txt`.

## Yang perlu dipahami sebelum membaca angkanya

Skor gabungan memakai bobot 1/3 untuk ketepatan, kecepatan, dan sinyal okular. Bobot itu **pilihan teknis untuk keperluan uji, bukan hasil kalibrasi empiris**, dan konfigurasi penelitiannya masih dinonaktifkan karena rujukan empirisnya belum ada. Skala yang aktif hanya untuk lima profil uji dengan rentang reaksi 100–1.500 ms.

Jadi angka yang keluar dari prototipe ini belum boleh dipakai sebagai penentu kesiapan seseorang bekerja. Yang sudah diuji adalah bahwa mesin skor berjalan sesuai aturannya sendiri, bukan bahwa skornya benar secara klinis.

## Anonimisasi dan cakupan

Identitas peserta uji pada kode dan dokumen diganti menjadi `TEST-P01` sampai `TEST-P05`. Yang tidak disertakan: data peserta, kartu RFID, rekaman sesi, dokumen administrasi kelompok, dan rekaman lokasi kerja.

## Hak penggunaan

Materi ini dipublikasikan oleh pemiliknya untuk ditinjau sebagai portofolio, tanpa lisensi open-source. Untuk penggunaan ulang di luar yang diizinkan hukum atau ketentuan GitHub, mintalah izin terlebih dahulu.
