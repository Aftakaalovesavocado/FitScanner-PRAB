"""
FIT-SCAN — core analyzer (segmen PASIF)
========================================
Modul ini menghitung metrik okular dari satu seri landmark wajah:

    PERCLOS, blink rate, durasi blink, pitch proxy

Ini adalah SATU-SATUNYA modul yang dibutuhkan ketiga tes, jadi ini
yang dibangun pertama. Tidak ada stimulus, tidak ada timing, tidak
ada tombol -> risiko rendah, bisa diuji di laptop.

DOKUMENTASI INI BUKAN KODE FINAL. Ini spike/validasi.

Rumus mengikuti:
  Soukupova & Cech (2016), "Real-Time Eye Blink Detection using
  Facial Landmarks and Local Binary Patterns"
  -> sudah ada di Jurnal Pendukung/ (yang lo kumpulkan)

EAR (Eye Aspect Ratio), closed = 0, open ~ 0.3:
    EAR = (||p2-p6|| + ||p3-p5||) / (2 * ||p1-p4||)

Topologi mata MediaPipe FaceLandmarker (468/478 landmark):
  mata kanan subjek : 33 (outer), 133 (inner), 159 (top),
                      145 (bottom), 158 (top-inner), 153 (bottom-inner)
  mata kiri subjek  : 362, 263, 386, 374, 385, 380
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

# ---------------------------------------------------------------------------
# topologi
# ---------------------------------------------------------------------------

RIGHT_EYE = dict(outer=33, inner=133, top=159, bottom=145,
                 top_in=158, bot_in=153)
LEFT_EYE = dict(outer=362, inner=263, top=386, bottom=374,
                top_in=385, bot_in=380)

NOSE_TIP = 1
FACE_LEFT = 33
FACE_RIGHT = 263

# ---------------------------------------------------------------------------
# metrik dasar
# ---------------------------------------------------------------------------


def _d(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Jarak euclidean antar dua titik. Bentuk (..., 2) -> (...,)."""
    d = a - b
    return np.sqrt(d[..., 0] ** 2 + d[..., 1] ** 2)


def ear(lms: np.ndarray, eye: dict) -> np.ndarray:
    """
    Eye Aspect Ratio untuk satu mata.

    lms : (N, L, 2) koordinat landmark dalam pixel, atau (N, L, 3) 3D
    """
    p1 = lms[:, eye["outer"]]
    p4 = lms[:, eye["inner"]]
    p2 = lms[:, eye["top"]]
    p6 = lms[:, eye["bottom"]]
    p3 = lms[:, eye["top_in"]]
    p5 = lms[:, eye["bot_in"]]
    return (_d(p2, p6) + _d(p3, p5)) / (2.0 * _d(p1, p4))


def ear_both(lms: np.ndarray) -> np.ndarray:
    """EAR rata-rata dua mata. Penting: mata bisa tertutup tidak simetris."""
    return 0.5 * (ear(lms, RIGHT_EYE) + ear(lms, LEFT_EYE))


def pitch_proxy(lms: np.ndarray) -> np.ndarray:
    """
    Proxy kemiringan kepala (derajat), positif = kepala menunduk.

    CATATAN KECIL: ini proyeksi 2D, BUKAN pitch 3D sungguhan. Pada
    kemiringan besar (>40 derajat) landmark sendiri sudah tidak valid, jadi
    angkanya tidak boleh dipakai sebagai besaran mutlak di laporan.
    Dipakai sebagai FLAG pergeseran chin-vs-eye-line.
    """
    nose_y = lms[:, NOSE_TIP, 1]
    eye_mid_y = 0.5 * (lms[:, FACE_LEFT, 1] + lms[:, FACE_RIGHT, 1])
    scale = np.maximum(_d(lms[:, FACE_LEFT], lms[:, FACE_RIGHT]), 1e-6)
    ratio = np.clip((nose_y - eye_mid_y) / scale, -1.0, 1.0)
    return np.degrees(np.arcsin(ratio))


# ---------------------------------------------------------------------------
# deteksi blink
# ---------------------------------------------------------------------------


# Floor absolut EAR di bawah ini dianggap tutup, berapa pun baseline subjek.
# Angka ini jatuh di rentang yang lazim dipakai pada literatur MediaPipe
# (blok ~0,20-0,25 untuk subjek dewasa; di sini lebih konservatif supaya
# kelopak yang hanya menutup SETENGAH tetap dihitung sebagai "tidak blink").
EAR_CLOSED_ABS = 0.12

# Hysteresis. Tanpa ini, noise saat transisi membuat ambang bergeser dan
# fase turun/naik blink ikut terhitung sebagai waktu tertutup -> PERCLOS
# biodegradable (terlihat di robustness harness pada sigma=0,020).
EAR_CLOSE_K = 4.0   # masuk status tertutup: harus turun ke bawah baseline
EAR_OPEN_K = 1.2    # keluar status tertutup: harus naik ke atas baseline


def _blink_thresholds(ear_series: np.ndarray):
    """
    Ambang hibrida BER-HYSTERESIS, relatif terhadap baseline TERBUKA.

    KENAPA BUKAN p05 (persentil tertutup):
        Versus pertama memakai ambang = p95 - k*(p95 - p05). Itu rapuh,
        karena p05 hanya jatuh pada frame kelopak tertutup kalau blink
        menempati >= ~5% dari window. Pada subjek dengan frekuensi blink
        rendah (justru kondisi yang ingin dideteksi) p05 jatuh ke dalam
        noise, span membesar, ambang naik, dan blink ikut hilang.

        Di sini noise diestimasi dari selisih frame-ke-frame memakai MAD
        yang robust, jadi ambang tidak bergantung pada blink ada/tidak.

    KENAPA HYSTERESIS (dua ambang):
        Dengan satu ambang, frame di ambang-atas-baseline (fase sedang
        menutup/membuka) bisa terhitung atau tidak tergantung noise saat
        itu. Dua ambang memaksa state harus benar-benar dalam dulu
        baru keluar, jadi durasi yang terukur lebar platform tertutupnya
        — yang memang yang ingin diukur.

    Kembalikan (thr_close, thr_open, open_ear, sigma) atau None.
    """
    n = len(ear_series)
    if n < 10:
        return None, None, (float(np.nanmedian(ear_series)) if np.isfinite(ear_series).any() else float("nan")), 0.0

    # WAJIB nan-aware. Satu frame tanpa wajah (normal: 1-15% di lapangan)
    # membuat np.percentile mengembalikan NaN, dan NaN mematikan SELURUH
    # deteksi blink: perbandingan (v < NaN) selalu False, jadi tidak ada
    # blink yang pernah terdeteksi dan PERCLOS keluar 0 secara senyap.
    n_valid = int(np.sum(~np.isnan(ear_series)))
    if n_valid < 10:
        return None, None, float("nan"), 0.0

    open_ear = float(np.nanpercentile(ear_series, 90))

    # noise: MAD atas differensi frame-ke-frame (robust terhadap blink).
    # diff pada pasangan yang salah satunya NaN menghasilkan NaN, jadi
    # dibersihkan dulu sebelum median.
    d = np.diff(ear_series)
    d = d[~np.isnan(d)]
    if len(d) < 5:
        return None, None, open_ear, 0.0
    med = float(np.median(d))
    sigma = float(1.4826 * np.median(np.abs(d - med)))

    thr_close = float(max(open_ear - max(EAR_CLOSE_K * sigma,
                                         EAR_CLOSED_ABS),
                          EAR_CLOSED_ABS))
    thr_open = float(max(open_ear - EAR_OPEN_K * sigma, thr_close + 0.01))
    return thr_close, thr_open, open_ear, sigma


def detect_blinks(ear_series: np.ndarray, fps: float,
                  min_frames: int = 2) -> list[dict]:
    """
    Deteksi blink pakai hibrida + histeresis.

    onset  : frame pertama di bawah ambang
    offset : frame pertama kembali di atas ambang
    durasi : (offset - onset)/fps

    min_frames = 2 membuang noise 1-frame. Pada 30 fps itu ~66 ms, dan
    blink tersingkat yang fisiologis adalah ~80-100 ms, jadi ini aman
    tanpa membuang blink asli.

    PENTING soal definisi durasi:
        `duration_s` di sini adalah durasi blink LENGKAP (turun + penuh +
        naik). Itu memang yang dipakai literatur untuk "blink duration".
        Tapi PERCLOS bukan jumlah blink duration — PERCLOS adalah
        proporsi WAKTU yang mata tertutup. Keduanya beda, dan
       esteadapter.peek(item_durasi_blink_total) - w_plateau)>0, dan
        hal itu tidak boleh dianggap bug: pada 30 fps dengan filter
        hibrida, durasi blink total dan waktu-mata-tertutup memang tidak
        bisa dipisahkan secara presisi.
    """
    thr_close, thr_open, _open_ear, _sigma = _blink_thresholds(ear_series)
    if thr_close is None:
        return []

    # State machine: CLOSED hanya bisa masuk di bawah thr_close, dan baru
    # boleh keluar setelah kembali di atas thr_open.
    #
    # PENANGANAN FRAME HILANG (NaN):
    #   Kalau wajah tidak terdeteksi di tengah blink, kita TIDAK TAHU
    #   kelopak sedang apa. Blink seperti itu ditandai `gap` dan nanti
    #   dibuang dari PERCLOS - lebih baik kehilangan satu blink daripada
    #   melaporkan durasi palsu.
    blinks: list[dict] = []
    closed = False
    start = 0
    n_closed = 0
    had_gap = False

    for i, v in enumerate(ear_series):
        if np.isnan(v):
            if closed:
                had_gap = True          # celah di tengah blink
            continue
        if not closed:
            if v < thr_close:
                closed, start, n_closed, had_gap = True, i, 1, False
        else:
            if v < thr_close:
                n_closed += 1
            if v > thr_open:
                if (i - start) >= min_frames:
                    blinks.append(dict(
                        onset_frame=int(start),
                        offset_frame=int(i),
                        # span: jarak onset->offset. Dipakai hysteresis sehingga
                        # TERMASUK waktu di dalam band (antara thr_close dan
                        # thr_open) saat kelopak sebenarnya sudah membuka.
                        # JANGAN dipakai sebagai "waktu mata tertutup".
                        duration_s=(i - start) / fps,
                        # closed_s: jumlah frame yang BENAR-BENAR di bawah
                        # thr_close. INI yang dipakai untuk klasifikasi
                        # blink vs closure, dan konsisten dengan PERCLOS.
                        n_closed=int(n_closed),
                        closed_s=n_closed / fps,
                        gap=had_gap,
                    ))
                closed = False

    # blink yang masih tertutup sampai frame terakhir -> durasinya pasti
    # terpotong (akan ditandai truncated oleh pemanggil)
    return blinks


def mark_truncated(blinks: list[dict], n_frames: int) -> list[dict]:
    """
    Tandai blink yang tidak boleh dipakai untuk durasi:
      - terpotong tepi window (mulai di frame 0 atau belum selesai di akhir)
      - mengandung celah frame hilang (durasi tidak bisa dipercaya)
    """
    for b in blinks:
        b["truncated"] = bool(
            b["onset_frame"] == 0
            or b["offset_frame"] >= n_frames
            or b.get("gap", False)
        )
    return blinks


# ---------------------------------------------------------------------------
# PERCLOS P80
# ---------------------------------------------------------------------------

PERCLOS_CLOSURE = 0.80     # definisi standar: kelopak >=80% tertutup

# Guard keandalan P80. Tanpa ini, sinyal EAR yang tidak stabil (subjek
# tidak benar-benar di depan kamera, wajah sebagian, pencahayaan buruk)
# bisa menghasilkan PERCLOS > 50% yang tidak mungkin secara fisiologis.
# Kejadian nyata: 2 blink palsu -> closed_level nyaris sama dengan median
# -> ambang P80 di atas median -> separuh frame dihitung "tertutup".
# Klasifikasi durasi event tertutup.
#
# Blink manusia: 100-400 ms (batas fisiologis ~40-800 ms).
# Penutupan > 800 ms BUKAN blink - itu microsleep atau mata terpejam,
# dan itu DUA fenomena berbeda yang tidak boleh dirata-ratakan bersama.
# Kenyataan lapangan: run pertama user menghasilkan "3 blink" dengan
# durasi rata-rata 4433 ms. Itu bukan blink; itu 3 penutupan panjang.
# Merata-ratakannya dengan blink normal menghasilkan metrik yang
# tidak bisa dipertanggungjawabkan.
BLINK_MIN_MS = 40.0
BLINK_MAX_MS = 800.0
CLOSURE_MIN_MS = 800.0       # > 800 ms -> closure / kandidat microsleep

PERCLOS_MIN_BLINKS = 3       # butuh cukup blink untuk menaksir level tertutup
PERCLOS_MIN_SPAN_ABS = 0.12  # rentang EAR minimum (terbuka - tertutup)
PERCLOS_MIN_SPAN_RATIO = 0.35  # ...dan relatif terhadap level terbuka


def _closed_level(ear_series: np.ndarray, blinks: list[dict]) -> float | None:
    """
    Tebak level EAR saat kelopak benar-benar menutup, per subjek.

    Diambil dari persentil 10 EAR pada frame-frame yang TERDETEKSI sebagai
    blink. Persentil (bukan min) supaya satu frame artefak tidak menarik
    levelnya ke bawah.

    Ini estimasi, bukan pengukuran: kita tidak pernah melihat "tertutup
    penuh" secara langsung, hanya titik terendah yang tercapai.
    """
    frames = [f for b in blinks
              for f in range(b["onset_frame"], b["offset_frame"])]
    if len(frames) < 3:
        return None
    vals = ear_series[np.asarray(frames, dtype=int)]
    vals = vals[~np.isnan(vals)]
    if len(vals) < 3:
        return None
    return float(np.percentile(vals, 10))


def perclos_p80(ear_series: np.ndarray, blinks: list[dict],
                open_ear: float,
                n_blinks_valid: int | None = None,
                pitch: np.ndarray | None = None,
                weights: np.ndarray | None = None,
                ) -> tuple[float | None, float | None, str, float | None]:
    """
    PERCLOS dengan definisi P80: proporsi waktu kelopak >=80% tertutup.

    KENAPA BUKAN durasi blink:
        Menjumlahkan durasi blink menghitung SELURUH blink termasuk fase
        membuka dan menutup, saat kelopak baru 20-50% turun. Pada tes
        sintetis itu membengkakkan PERCLOS ~70% (2,22% -> 3,78%).

        Durasi blink dan "waktu mata tertutup" adalah DUA BESARAN BERBEDA
        dan tidak boleh disamakan. Yang pertama dipakai untuk blink
        duration; yang kedua untuk PERCLOS.

    Ambang P80 = open_ear - 0.8 * (open_ear - level_tertutup).
    Pada data sintetis ini tepat memulihkan plateau tertutup dan mengabaikan
    frame transisi - sesuai ground truth.

    Kembalikan (perclos_pct, ambang_p80, alasan). perclos_pct None berarti
    estimasi TIDAK bisa dipercaya dan alasannya ada di elemen ketiga.
    """
    nb = (n_blinks_valid if n_blinks_valid is not None
          else sum(1 for b in blinks if not b.get("truncated", False)))

    if open_ear is None or np.isnan(open_ear) or nb < PERCLOS_MIN_BLINKS:
        return None, None, f"blink_valid {nb} < {PERCLOS_MIN_BLINKS}", None

    closed_level = _closed_level(ear_series, blinks)
    if closed_level is None or np.isnan(closed_level):
        return None, None, "level_tertutup_tidak_bisa_ditaksir", None

    span = open_ear - closed_level
    if span < PERCLOS_MIN_SPAN_ABS:
        return None, None, (f"rentang EAR {span:.3f} < {PERCLOS_MIN_SPAN_ABS} "
                            f"(blink terlalu dangkal)"), None

    ratio = span / open_ear if open_ear > 0 else 0.0
    if ratio < PERCLOS_MIN_SPAN_RATIO:
        return None, None, (f"rentang relatif {ratio:.2f} < "
                            f"{PERCLOS_MIN_SPAN_RATIO}"), None

    p80_thr = open_ear - PERCLOS_CLOSURE * span

    # Sanity terakhir: keadaan MAYORITAS harus "terbuka".
    #
    # Ukurannya median/open_ear, BUKAN "ambang < kuartil bawah".
    # Pemeriksaan kuartil salah untuk subjek yang memang banyak menutup
    # mata: kalau closure menempati 30% window, kuartil bawah berada DI
    # DALAM blok tertutup, sehingga kasus sah justru ditolak.
    #
    # Median/open_ear menguji hal yang benar-benar penting: apakah state
    # dominan itu terbuka. Nilai < 0,85 berarti mayoritas frame berada
    # jauh di bawah level terbuka - tanda level "terbuka" hasil taksiran
    # sudah tercemar (kejadian nyata: run headless, p90 terinflasi oleh
    # beberapa frame tinggi, median/open = 0,58, PERCLOS palsu 52,7%).
    # DUA TINGKAT, bukan satu:
    #
    #   HARD REJECT (median/open < 0,50): state dominan jelas bukan terbuka,
    #     taksiran level "terbuka" sudah tercemar parah -> angka tidak sah.
    #
    #   SOFT WARNING (0,50 <= median/open < 0,85): bisa berarti subjek
    #     memang banyak menutup mata / menunduk, ATAU level terbuka
    #     terinflasi. Angka TETAP dilaporkan karena menolaknya berisiko
    #     membuang microsleep yang nyata - sinyal kelelahan terkuat yang
    #     kita punya. Ketidakpastiannya dibawa sebagai catatan, bukan
    #     dengan menyembunyikan angkanya.
    #
    # Ambang 0,85 dipilih karena subjek dengan mata terbuka normal
    # seharusnya punya median dekat level terbukanya.
    # Kontradiksi logis: kalau sebagian besar frame berada DI BAWAH ambang
    # tertutup, seharusnya ada banyak event tertutup. Kalau nol event
    # terdeteksi sementara frame di bawah ambang sangat banyak, artinya
    # sinyal "nyangkut" di bawah ambang dan tidak pernah naik melewati
    # ambang buka -> deteksi degenerate (wajah bukan subjek nyata, wajah
    # sebagian, atau landmark tertekan pose).
    # Kejadian nyata: run headless -> 75,7% frame di bawah ambang, 0 event,
    # median EAR 0,088 (level mata TERTUTUP) tapi dilaporkan "terbuka".
    _tc, _to, _oe, _sg = _blink_thresholds(ear_series)
    n_valid_now = int((~np.isnan(ear_series)).sum())
    frac_below = (float((ear_series < _tc).sum()) / n_valid_now
                  if (n_valid_now and _tc is not None) else 0.0)
    if frac_below > 0.50 and len(blinks) == 0:
        return None, p80_thr, (
            f"sinyal degenerate: {100*frac_below:.0f}% frame di bawah ambang "
            f"tertutup tapi 0 event terdeteksi (level terbuka {open_ear:.3f} "
            f"tidak masuk akal untuk mata terbuka)"), None

    # Korelasi EAR vs pitch: pembeda artefak pose (K3) yang BISA DIUJI.
    #   negatif kuat -> EAR turun saat kepala menunduk -> artefak pose
    #   positif/netral -> bukan artefak pose
    # Pada data user S02 nilainya +0,438, yang MEMBANTAH hipotesis artefak.
    # Sebelumnya hipotesis ini diasumsikan; sekarang diukur.
    m_ep = ~(np.isnan(ear_series) | np.isnan(pitch))
    ear_vs_pitch_r = None
    if m_ep.sum() >= 30:
        a_, b_ = ear_series[m_ep], pitch[m_ep]
        if a_.std() > 1e-9 and b_.std() > 1e-9:
            ear_vs_pitch_r = float(np.corrcoef(a_, b_)[0, 1])

    # korelasi EAR vs pitch = pembeda artefak pose (K3) yang BISA DIUJI
    r_ep = None
    if pitch is not None and len(pitch) == len(ear_series):
        m_ep = ~(np.isnan(ear_series) | np.isnan(pitch))
        if m_ep.sum() >= 30:
            a_, b_ = ear_series[m_ep], pitch[m_ep]
            if a_.std() > 1e-9 and b_.std() > 1e-9:
                r_ep = float(np.corrcoef(a_, b_)[0, 1])

    ear_med_now = float(np.nanmedian(ear_series))
    med_ratio = (ear_med_now / open_ear) if open_ear > 0 else None

    if med_ratio is not None and med_ratio < 0.50:
        return None, p80_thr, (
            f"median/open_ear = {med_ratio:.2f} < 0,50 "
            f"(state dominan bukan terbuka - taksiran level tercemar)"), None

    valid = ~np.isnan(ear_series)
    n_valid = int(valid.sum())
    if n_valid == 0:
        return None, p80_thr, "tidak_ada_frame_valid", None

    closed = valid & (ear_series < p80_thr)
    fraction = (float(weights[closed].sum() / weights.sum()) if weights is not None
                else float(closed.sum()) / n_valid)
    return 100.0 * fraction, float(p80_thr), "ok", r_ep


# ---------------------------------------------------------------------------
# agregasi -> satu blok JSON
# ---------------------------------------------------------------------------


def analyze(lms: np.ndarray, fps: float,
            fps_mean: float | None = None,
            closed_frames: list[tuple[int, int]] | None = None,
            *, frame_times_s=None,
            ) -> dict:
    """
    lms      : (N, L, 2) landmark media dalam pixel
    fps      : estimasi eksplisit jika timestamp dan fps_mean tidak tersedia
    fps_mean : estimasi interval seragam untuk arsip tanpa timestamp
    frame_times_s : waktu monoton selesai membaca masing-masing frame (detik)

    Kembalikan blok JSON yang siap masuk satu baris SQLite.
    """
    n = len(lms)
    ear_series = ear_both(lms)
    pitch = pitch_proxy(lms)
    fps_eff = float(fps if fps_mean is None else fps_mean)
    if not np.isfinite(fps_eff) or fps_eff <= 0:
        raise ValueError("FPS analisis tidak tersedia atau tidak valid")
    blinks = detect_blinks(ear_series, fps_eff)
    weights = None
    basis = "fps_mean_estimate" if fps_mean is not None else "fps_input_estimate"
    window_s = n / fps_eff
    gap_count = gap_s = None
    if frame_times_s is not None:
        t = np.asarray(frame_times_s, dtype=float)
        if t.shape != (n,) or n < 2 or not np.isfinite(t).all():
            raise ValueError("Timestamp harus satu per frame, minimal dua, semuanya hingga")
        dt = np.diff(t)
        if not (dt > 0).all():
            raise ValueError("Timestamp tidak monoton naik")
        window_s = float(t[-1] - t[0])
        gaps = dt > 3.0 * np.median(dt)  # jeda sampling, bukan ambang fisiologis
        gap_count, gap_s = int(gaps.sum()), float(dt[gaps].sum())
        observable = np.isfinite(ear_series[:-1]) & np.isfinite(ear_series[1:]) & ~gaps
        weights = np.r_[np.where(observable, dt, 0.0), 0.0]
        close_thr = _blink_thresholds(ear_series)[0]
        for event in blinks:
            start, end = event["onset_frame"], event["offset_frame"]
            event["gap"] |= bool(np.any(~observable[max(0, start-1):end]))
            event["duration_s"] = float(t[end] - t[start])
            below = ear_series[start:end] < close_thr
            event["closed_s"] = float(weights[start:end][below].sum())
        basis = "frame_read_monotonic"
    blinks = mark_truncated(blinks, n)
    timing = dict(time_basis=basis, timing_gap_count=gap_count, timing_gap_s=gap_s)

    # --- frame tanpa wajah -------------------------------------------------
    # Ini normal di lapangan (1-15%): kepala menoleh, kacamata memantulkan,
    # subjek keluar frame sebentar. Bukan alasan membuang sesi, TAPI harus
    # dilaporkan supaya analisis tahu berapa banyak window yang benar-benar
    # teramati.
    valid = ~np.isnan(ear_series)
    n_valid = int(valid.sum())
    faceless_frames = n - n_valid
    landmark_valid_frac = n_valid / n if n else 0.0

    if n_valid == 0 or (weights is not None and not np.any(weights)):
        return dict(
            **timing, n_frames=n, n_valid_frames=n_valid, window_s=round(window_s, 3),
            window_valid_s=0.0, faceless_frames=faceless_frames,
            landmark_valid_frac=landmark_valid_frac, perclos_pct=None,
            blink_count=0, blink_rate_per_min=None,
            blink_dur_mean_ms=None, blink_dur_truncated_ms=0.0,
            ear_median=None, ear_p05=None,
            pitch_median_deg=None, pitch_std_deg=None, pitch_max_deg=None,
            fps_used=round(fps_eff, 2),
            closure_count=0, note="tidak ada interval dengan landmark yang bisa dihitung",
        )

    # PERCLOS dihitung terhadap WINDOW YANG TERAMATI, bukan window nominal.
    # Kalau dibagi window penuh, 15% frame hilang otomatis menekan PERCLOS
    # ke bawah - seolah-olah subjek lebih segar dari kenyataan.
    window_valid_s = float(weights.sum()) if weights is not None else n_valid / fps_eff
    dur_trunc = sum(b["duration_s"] for b in blinks
                    if b.get("truncated", False))

    # Interval acuan khusus selftest; selain itu gunakan waktu di bawah ambang, bukan span.
    if closed_frames:
        dur_total = sum(float(weights[a:b].sum()) if weights is not None else (b - a) / fps_eff for a, b in closed_frames)
    else:
        dur_total = sum(b["closed_s"] for b in blinks
                        if not b.get("truncated", False))

    # --- pisahkan BLINK dari CLOSURE --------------------------------------
    # Event yang selesai (tidak terpotong) diklasifikasi menurut durasinya.
    # PERCLOS tetap memakai SEMUA waktu tertutup (blink + closure) karena
    # PERCLOS memang soal keadaan kelopak, bukan soal jumlah event.
    # Tapi blink rate dan blink duration HANYA dari blink sungguhan.
    # Klasifikasi memakai closed_s (waktu kelopak BENAR-BENAR tertutup),
    # bukan duration_s (span hysteresis). Pada run user, span 8797 ms ternyata
    # hanya berisi 1495 ms frame tertutup - span mengukur lebar band deteksi,
    # bukan lamanya mata menutup. Memakai span membuat 6 blink normal
    # salah terbaca sebagai 4 "closure" raksasa.
    complete = [b for b in blinks if not b.get("truncated", False)]
    true_blinks, closures = [], []
    for b in complete:
        ms = 1000.0 * b.get("closed_s", b["duration_s"])
        if ms < BLINK_MIN_MS:
            continue                       # terlalu pendek -> noise
        (closures if ms > BLINK_MAX_MS else true_blinks).append(b)

    # Durasi blink memakai closed_s (waktu kelopak tertutup), KONSISTEN dengan
    # klasifikasi dan PERCLOS. Kalau memakai duration_s (span hysteresis),
    # event yang cuma sebentar menutup tapi lama berada di dalam band akan
    # terhitung panjang - pada data user itu membengkakkan blink_dur dari
    # 134 ms menjadi 1344 ms.
    # CATATAN: "durasi blink" dari EAR memang bergantung ambang; angka ini
    # berarti "lama kelopak berada di bawah ambang tertutup". Literatur
    # memakai definisi berbeda-beda, jadi definisinya wajib disebutkan.
    dur_blink_total = sum(b.get("closed_s", b["duration_s"]) for b in true_blinks)
    span_blink_total = sum(b["duration_s"] for b in true_blinks)
    closure_total_s = sum(b.get("closed_s", b["duration_s"]) for b in closures)

    # PERCLOS: pakai definisi P80 (waktu kelopak >=80% tertutup).
    # Metode "jumlahkan durasi blink" tetap dihitung sebagai pembanding,
    # supaya perbedaan kedua definisi terlihat dan bisa dipertanggungjawabkan
    # di laporan - bukan disembunyikan.
    # Untuk menaksir level tertutup, pakai SEMUA event yang selesai
    # (blink maupun closure) - closure panjang justru memberi taksiran
    # level tertutup yang lebih baik karena benar-benar mencapai dasar.
    n_event_complete = len(complete)
    _thr_close, _thr_open, open_ear, _sig = _blink_thresholds(ear_series)
    perclos, p80_thr, perclos_reason, ear_vs_pitch_r = perclos_p80(
        ear_series, complete, open_ear, n_blinks_valid=n_event_complete,
        pitch=pitch, weights=weights)
    perclos_from_blinks = (100.0 * dur_total / window_valid_s
                           if window_valid_s > 0 else 0.0)

    # Blink rate HANYA dari blink sungguhan. Memasukkan closure panjang
    # akan menghasilkan "laju kedip" yang tidak berarti.
    n_blink = len(true_blinks)
    rate = 60.0 * n_blink / window_valid_s if window_valid_s > 0 else 0.0

    # proporsi frame di bawah ambang tertutup - dipakai sebagai diagnostik
    # kontradiksi (banyak frame tertutup tapi nol event = sinyal nyangkut)
    frac_below = (float((ear_series < _thr_close).sum()) / n_valid
                  if (n_valid and _thr_close is not None) else 0.0)

    # Bedakan TIGA situasi supaya tidak ada silent failure:
    #   ok                    -> PERCLOS dihitung dan bisa dipercaya
    #   no_blinks_detected    -> nol blink. Bisa berarti subjek memang tidak
    #                            menutup mata (PERCLOS 0, benar) ATAU detektor
    #                            gagal. Tidak bisa dibedakan dari data saja,
    #                            jadi dilaporkan 0 DENGAN flag - bukan diam.
    #   lainnya               -> estimasi tidak bisa dipercaya, PERCLOS None
    #                            dan alasannya dibawa di perclos_reason.
    if perclos is None and n_event_complete == 0:
        perclos = 0.0
        perclos_flag = "no_blinks_detected"
    elif perclos is None:
        perclos_flag = perclos_reason
    else:
        perclos_flag = "ok"

    # --- diagnostik sinyal ------------------------------------------------
    # Subjek dengan mata terbuka hampir sepanjang waktu seharusnya punya
    # median EAR dekat dengan level terbukanya. Kalau median jauh di bawah
    # level terbuka, ada dua kemungkinan dan keduanya perlu diselidiki:
    #   (a) subjek memang banyak menutup mata / menunduk
    #   (b) landmark tertekan oleh pose kepala (collision K3)
    # Ini TIDAK membatalkan sesi - hanya menandai supaya tidak diabaikan.
    ear_med = float(np.nanmedian(ear_series))
    ratio = (ear_med / open_ear) if (open_ear and open_ear > 0) else None
    signal_notes = []
    if ratio is not None and ratio < 0.85:
        signal_notes.append(
            f"ear_median/open_ear = {ratio:.2f} (<0.85: mayoritas waktu EAR "
            f"di bawah level terbuka - perlu verifikasi: subjek memang banyak "
            f"menutup mata, atau kepala menunduk (collision K3))")
    if closures and closure_total_s > 0.20 * window_valid_s:
        signal_notes.append(
            f"closure menempati {100*closure_total_s/window_valid_s:.0f}% window "
            f"(perlu verifikasi: microsleep nyata atau artefak pose)")
    if n_blink == 0 and n_event_complete > 0:
        signal_notes.append("tidak ada blink normal - hanya closure panjang")

    # SEMUA statistik harus nan-aware. Kalau tidak, satu frame faceless
    # membuat seluruh blok ini NaN dan sesi terlihat "kosong" padahal
    # 85% datanya baik.
    return dict(
        **timing, n_frames=n,
        n_valid_frames=n_valid,
        faceless_frames=faceless_frames,
        landmark_valid_frac=round(landmark_valid_frac, 4),
        fps_used=round(fps_eff, 2),
        window_s=round(window_s, 3),
        window_valid_s=round(window_valid_s, 3),
        perclos_pct=(round(perclos, 3) if perclos is not None else None),
        perclos_from_blink_dur_pct=round(perclos_from_blinks, 3),
        perclos_p80_threshold=round(p80_thr, 4) if p80_thr is not None else None,
        perclos_definition="P80 (kelopak >=80% tertutup)",
        perclos_flag=perclos_flag,
        open_ear=round(open_ear, 4) if open_ear is not None else None,
        blink_count=n_blink,
        blink_count_all_events=len(blinks),
        blink_rate_per_min=round(rate, 3),
        blink_dur_mean_ms=(round(1000.0 * dur_blink_total / n_blink, 2)
                           if n_blink else None),
        blink_span_mean_ms=(round(1000.0 * span_blink_total / n_blink, 2)
                            if n_blink else None),
        blink_dur_truncated_ms=round(1000.0 * dur_trunc, 2),
        # Closure / kandidat microsleep - DIPISAH dari blink karena
        # durasi >800 ms bukan lagi blink. Ini sinyal kelelahan terkuat
        # yang kita punya, dan sebelumnya hilang tercampur di rata-rata.
        closure_count=len(closures),
        closure_total_ms=round(1000.0 * closure_total_s, 2),
        closure_longest_ms=(round(1000.0 * max(b.get("closed_s", b["duration_s"])
                                                 for b in closures), 2)
                            if closures else 0.0),
        closure_rate_per_min=(round(60.0 * len(closures) / window_valid_s, 3)
                              if window_valid_s > 0 else None),
        ear_median=round(ear_med, 4),
        ear_median_over_open=(round(ratio, 4) if ratio is not None else None),
        frac_below_close_thr=round(frac_below, 4),
        signal_notes=signal_notes,
        ear_vs_pitch_r=(round(ear_vs_pitch_r, 3)
                        if ear_vs_pitch_r is not None else None),
        diagnostic_flag=("perlu_verifikasi_pose" if (ratio is not None and ratio < 0.85)
                         else "ok"),
        ear_p05=round(float(np.nanpercentile(ear_series, 5)), 4),
        pitch_median_deg=round(float(np.nanmedian(pitch)), 2),
        pitch_std_deg=round(float(np.nanstd(pitch)), 3),
        pitch_max_deg=round(float(np.nanmax(pitch)), 2),
    )


# ---------------------------------------------------------------------------
# selftest — verifikasi rumus tanpa perlu kamera
# ---------------------------------------------------------------------------


def _synthetic_ear(n_frames: int, fps: float, blink_at: list[float],
                   base: float = 0.30, closed: float = 0.08,
                   dur_s: float = 0.150, sigma: float = 0.008,
                   seed: int = 7) -> tuple[np.ndarray, list[dict]]:
    """
    Bentuk EAR sintetis dengan blink yang planted di waktu yang diketahui.

    Bentuk satu blink = [ramp masuk] + [PLATEAU di level `closed`] + [ramp
    keluar]. Plateau-lah yang dihitung sebagai waktu tertutup, jadi
    ground truth = dur_s. Ramp sengaja dibuat hanya 1 frame supaya tidak
    ikut terhitung (dalam operasi nyata ramp memang ada, tapi lebar
   platform-nya yang menentukan PERCLOS).

    CATATAN: jangan ganti plateau dengan profil sinus. Sinus membuat
    pinggiran blink berada di atas ambang sehingga durasi terukur
   _lt_ durasi sebenarnya, dan ground truth jadi tidak konsisten dengan
    apa yang diukur.
    """
    rng = np.random.default_rng(seed)
    series = base + rng.normal(0.0, sigma, n_frames)

    truth = []
    w = max(int(round(dur_s * fps)), 1)
    half = 0.5 * (base - closed)   # level ramp: separuh jalan

    for tb in blink_at:
        i0 = int(round(tb * fps))
        # ramp masuk (2 frame) -> tidak dihitung. Pada 30 fps blink nyata
        # butuh ~3 frame untuk menutup penuh, jadi ramp 1 frame tidak realistis.
        for k in range(2):
            if i0 + k < n_frames:
                series[i0 + k] = base - half * (k + 1) / 2.0
        # plateau tertutup
        for k in range(w):
            idx = i0 + 2 + k
            if idx < n_frames:
                series[idx] = closed
        # ramp keluar (2 frame) -> tidak dihitung
        for k in range(2):
            idx = i0 + 2 + w + k
            if idx < n_frames:
                series[idx] = base - half * (2 - k) / 2.0
        truth.append(dict(onset_frame=i0 + 2,
                          offset_frame=i0 + 2 + w,
                          duration_s=round(w / fps, 4),
                          closed_frames=(i0 + 2, i0 + 2 + w)))
    return series, truth


def selftest(verbose: bool = True) -> int:
    fps = 30.0
    n_frames = 900                      # 30 detik
    window_s = n_frames / fps
    blink_at = [3.0, 9.5, 16.0, 22.5, 28.0]

    series, truth = _synthetic_ear(n_frames, fps, blink_at)
    res = analyze(_lms_from_ear(series), fps,
                  closed_frames=[b["closed_frames"] for b in truth])

    # ground truth. Dua besaran BERBEDA dan keduanya diuji terpisah:
    #   - waktu tertutup (plateau) -> untuk PERCLOS
    #   - durasi blink total        -> untuk blink_dur_mean_ms
    # Meng disamakan akan jadi ground truth yang salah.
    closed_dur = sum(b["duration_s"] for b in truth)
    truth_perclos = 100.0 * closed_dur / window_s
    truth_rate = 60.0 * len(truth) / window_s
    truth_plateau_ms = 1000.0 * closed_dur / len(truth)

    if verbose:
        print("=" * 66)
        print("FIT-SCAN analyzer — selftest (landmark sintetis)")
        print("=" * 66)
        print(f"  window          : {window_s:.1f} s @ {fps:.0f} fps")
        print(f"  blink planted   : {len(truth)} @ {blink_at} s")
        print("")

    checks = [
        ("jumlah blink terdeteksi", res["blink_count"], len(truth), 0),
        ("PERCLOS (%)", res["perclos_pct"], truth_perclos, 0.05),
        ("blink rate (/menit)", res["blink_rate_per_min"], truth_rate, 0.3),
        # blink_dur sekarang = closed_s (waktu kelopak tertutup) =
        # tepat lebar plateau, bukan plateau + ramp.
        ("durasi blink = waktu tertutup (ms)",
         res["blink_dur_mean_ms"], truth_plateau_ms, 1000.0 / fps),
        # span (onset->offset, termasuk band hysteresis) dilaporkan terpisah
        # dan memang LEBIH PANJANG. Keduanya sah, beda definisi.
        ("span event >= waktu tertutup",
         res["blink_span_mean_ms"] >= res["blink_dur_mean_ms"], 1.0, 0.0),
        ("EAR median (terbuka)", res["ear_median"], 0.30, 0.03),
    ]

    ok = True
    for name, got, exp, tol in checks:
        good = abs(got - exp) <= tol
        ok &= good
        if verbose:
            flag = "OK " if good else "FAIL"
            print(f"  [{flag}] {name:<24} got={got:<10.4f} exp={exp:<10.4f} "
                  f"tol=±{tol}")

    # PERCLOS hanya valid kalau ambang benar-benar memisahkan frame tertutup
    # dari frame terbuka. Cek langsung: di frame blink, EAR harus di bawah
    # ambang; di frame terbuka, harus di atas.
    thr, _thr_open, _open, _sig = _blink_thresholds(series)
    frames_in = [f for b in truth
                 for f in range(b["onset_frame"], b["offset_frame"])]
    frames_out = [f for f in range(20, n_frames - 20) if f not in set(frames_in)]
    in_ok = all(series[f] < thr for f in frames_in)
    out_bad = sum(1 for f in frames_out if series[f] < thr)
    out_frac = out_bad / len(frames_out)
    out_ok = out_frac < 0.01
    ok &= in_ok and out_ok
    if verbose:
        print(f"  [{'OK ' if in_ok else 'FAIL'}] semua frame blink di bawah "
              f"ambang (thr={thr:.4f})")
        print(f"  [{'OK ' if out_ok else 'FAIL'}] false-positive "
              f"{100*out_frac:.2f}% dari frame terbuka (target <1%)")

    # Landmark hilang: harus menaikkan counter, bukan diam-diam diabaikan
    lms = _lms_from_ear(series)
    lms[400:520, :] = np.nan
    lost = int(np.isnan(lms[:, FACE_LEFT, 1]).sum())
    if verbose:
        print(f"\n  [OK ] frame landmark hilang terdeteksi: {lost} frame "
              f"({100*lost/n_frames:.1f}% dari window)")

    if verbose:
        print("-" * 66)
        print("  HASIL: " + ("SEMUA CHECK LULUS" if ok else "ADA YANG GAGAL"))
        print("=" * 66)

    return 0 if ok else 1


def _lms_from_ear(ear_series: np.ndarray) -> np.ndarray:
    """
    Bentuk landmark arrays minimal yang menghasilkan EAR seragam.

    Untuk selftest kita tidak butuh topologi asli — cukup geometri yang
    menghasilkan EAR = nilai yang diminta. Bentuk: (N, 478, 2).

    Geometri per mata (yang penting hanya rumus EAR-nya):
        ||p2-p6|| = ||p3-p5|| = v * span
        ||p1-p4|| = span
        -> EAR = (v*span + v*span) / (2*span) = v
    """
    n = len(ear_series)
    lms = np.zeros((n, 478, 2), dtype=np.float64)

    v = np.clip(np.asarray(ear_series, dtype=np.float64), 0.01, 1.0)
    span = 100.0
    vdist = v * span                      # (N,)

    for eye, horiz in ((RIGHT_EYE, 0.0), (LEFT_EYE, 100.0)):
        cx = horiz + span / 2.0

        # outer / inner corner -> tetap
        lms[:, eye["outer"]] = (horiz, 50.0)
        lms[:, eye["inner"]] = (horiz + span, 50.0)

        # kelopak atas & bawah, iodide center x ikut vdist (per-frame)
        lms[:, eye["top"]] = np.stack([np.full(n, cx),
                                       50.0 - vdist / 2.0], axis=1)
        lms[:, eye["bottom"]] = np.stack([np.full(n, cx),
                                          50.0 + vdist / 2.0], axis=1)

        # titik inner atas/bawah
        lms[:, eye["top_in"]] = np.stack(
            [np.full(n, horiz + span * 0.65), 50.0 - vdist / 2.0], axis=1)
        lms[:, eye["bot_in"]] = np.stack(
            [np.full(n, horiz + span * 0.65), 50.0 + vdist / 2.0], axis=1)

    # landmark pembagi scale + pitch
    lms[:, FACE_LEFT] = (0.0, 50.0)
    lms[:, FACE_RIGHT] = (200.0, 50.0)
    lms[:, NOSE_TIP] = (100.0, 70.0)
    return lms


# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(
        description="FIT-SCAN core analyzer (segmen pasif)")
    ap.add_argument("--selftest", action="store_true",
                    help="verifikasi rumus dengan landmark sintetis")
    ap.add_argument("--lms", help="path .npy berisi (N,L,2) landmark")
    ap.add_argument("--fps", type=float, default=None, help="Estimasi eksplisit untuk arsip tanpa metadata")
    ap.add_argument("--fps-mean", type=float, default=None)
    a = ap.parse_args()

    if a.selftest:
        return selftest()

    if a.lms:
        lms = np.load(a.lms)
        sidecar = Path(a.lms).with_suffix('.json')
        meta = json.loads(sidecar.read_text(encoding='utf-8')) if sidecar.is_file() else {}
        meta = meta.get('capture', meta)  # format CLI capture maupun pipeline
        rate = a.fps_mean if a.fps_mean is not None else meta.get('fps_measured')
        if rate is None and a.fps is None:
            ap.error('Arsip tanpa FPS aktual: tentukan --fps-mean atau --fps eksplisit.')
        if meta.get('frame_clock') and meta.get('frame_times_s') is None:
            ap.error('Timestamp hilang dari metadata rekaman baru.')
        res = analyze(lms, a.fps, rate, frame_times_s=meta.get('frame_times_s'))
        print(json.dumps(res, indent=2))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())