# MANIFEST — paket publik FIT-SCAN

Total berkas: **46** · **1019.7 KB**

## Tahap yang sudah terbit

| Tahap | Isi | Berkas |
|---|---|---|
| 1 | mesin skor + dokumen rancangan | 13 |
| 2 | akuisisi kamera, analisis okular, dan uji sintetis | 6 |
| 3 | kios lokal, panel, dan integrasi hasil | 25 |

## Yang sengaja TIDAK disertakan

| Item | Alasan |
|---|---|
| `participants.json`, `rfid_cards.json` | identitas peserta dan UID kartu asli |
| `runs/` | rekaman sesi memuat NIM dan metrik per orang |
| `Administrasi/`, `Present/` | dokumen internal kelompok |
| Foto/video set alat kerja | milik lokasi kerja, bukan materi publik |
| `_backup/`, `_arsip/` | salinan historis, bukan kode aktif |
| `.venv/` | lingkungan lokal |

## Catatan sanitasi

Path mesin lokal diganti `%USERPROFILE%` / `<PROJECT_ROOT>`. Tidak ada nilai kredensial di berkas yang diterbitkan.

## Daftar berkas

| Berkas | Bytes |
|---|---|
| `.gitignore` | 118 |
| `README.md` | 4,286 |
| `code/analyzer.py` | 39,967 |
| `code/capture.py` | 22,772 |
| `code/experimental_scoring_config.json` | 1,238 |
| `code/kiosk.py` | 23,006 |
| `code/kiosk_panel.py` | 5,602 |
| `code/panel_gpio.py` | 1,376 |
| `code/participants.py` | 3,193 |
| `code/pipeline.py` | 10,931 |
| `code/results_store.py` | 12,099 |
| `code/rfid_identity.py` | 4,092 |
| `code/scoring.py` | 14,508 |
| `code/scoring_config.json` | 683 |
| `code/session_guard.py` | 2,722 |
| `code/static/app-light.css` | 13,107 |
| `code/static/fonts/poppins/OFL.txt` | 4,385 |
| `code/static/fonts/poppins/Poppins-Bold.ttf` | 155,996 |
| `code/static/fonts/poppins/Poppins-Medium.ttf` | 158,576 |
| `code/static/fonts/poppins/Poppins-Regular.ttf` | 160,316 |
| `code/static/fonts/poppins/Poppins-SemiBold.ttf` | 157,312 |
| `code/static/fonts/poppins/README.md` | 671 |
| `code/static/panel-ui.js` | 3,194 |
| `code/static/profiles.css` | 1,623 |
| `code/static/results-ui.js` | 8,254 |
| `code/static/results.css` | 2,755 |
| `code/static/results.html` | 4,184 |
| `code/static/results.js` | 4,885 |
| `code/static/rfid-ui.js` | 2,298 |
| `code/static/session-design.css` | 19,455 |
| `code/static/session-lock.js` | 2,823 |
| `code/static/session.html` | 40,489 |
| `code/static/tes_a.html` | 14,133 |
| `code/tes_a.py` | 18,471 |
| `code/test_experimental_scoring.py` | 6,298 |
| `code/test_frame_timing.py` | 4,326 |
| `code/test_results_api.py` | 23,164 |
| `code/test_robustness.py` | 8,519 |
| `code/test_scoring.py` | 14,530 |
| `code/test_session_locking.py` | 18,370 |
| `code/uji_kedip_v2.py` | 1,938 |
| `docs/FIT-SCAN_Alur_Sistem.md` | 15,492 |
| `docs/FIT-SCAN_Rancangan_Skor.md` | 7,645 |
| `docs/FIT-SCAN_Riset_Eye_Reflex_OSPAT.md` | 13,628 |
| `docs/PARAMETER_EKSPERIMEN.md` | 4,946 |
| `docs/SKOR_DAN_KALIBRASI.md` | 5,828 |
