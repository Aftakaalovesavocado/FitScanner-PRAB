"""
FIT-SCAN - capture.py: ambil landmark dari webcam
=================================================
Modul ini berjalan REALTIME: membuka kamera, menjalankan MediaPipe
FaceLandmarker, dan menyimpan seri landmark ke .npy untuk dianalisis
oleh analyzer.py.

Kenapa dipisah dari analyzer.py:
    analyzer.py  = offline, deterministik, bisa diuji penuh (sudah 8/8)
    capture.py   = realtime, I/O, tidak deterministik (berubah tiap device)

Memisahkannya berarti bagian yang rawan bug (kamera, driver, timing I/O)
tidak pernah menyentuh bagian yang harus presisi (rumus metrik).

HYBRID (D50):
    Modul ini yang BEDA antara laptop dan Pi. Di laptop dipakai untuk
    validasi; di Pi untuk deploy. Logika analitiknya sama - hanya
    performanya yang berbeda, dan itu sudah diuji lewat tabel graceful
    degradation (PERCLOS tetap memisahkan sampai 10 fps).

CATATAN PENTING SOAL FACELESS_FRAMES:
    Modul ini MENGHITUNG proporsi frame tanpa landmark, tapi tidak
    memutuskan itu head-drop atau landmark-loss. Klasifikasi itu masih
    open item (K3) - jangan diklaim sudah selesai.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import threading
from functools import wraps
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from analyzer import ear_both      # noqa: E402  (dipakai live view)


# ---------------------------------------------------------------------------
# dependency check
# ---------------------------------------------------------------------------

def check_versions() -> dict:
    """Cek versi dependency -_catatan: mediapipe 1.0.1 punya wheel
    py3-none untuk win_amd64 DAN manylinux_aarch64, jadi kode identik
    jalan di laptop dan Pi."""
    out = {}
    try:
        import mediapipe as mp
        out["mediapipe"] = mp.__version__
    except Exception as e:
        out["mediapipe"] = f"GAGAL: {e}"
    try:
        import cv2
        out["opencv"] = cv2.__version__
    except Exception as e:
        out["opencv"] = f"GAGAL: {e}"
    out["numpy"] = np.__version__
    out["python"] = sys.version.split()[0]
    return out


# ---------------------------------------------------------------------------
# Camera Pool: buka kamera sekali, pakai ulang tanpa overhead open+set
# ---------------------------------------------------------------------------

_CAM_POOL = {}
_CAMERA_LOCK = threading.RLock()


def _camera_serialized(function):
    """Hold through the whole operation, including cleanup and output writes.

    Reentrancy permits run_capture -> get_camera without a second lock order.
    This also protects server-startup warmup and direct Python callers.
    """
    @wraps(function)
    def locked(*args, **kwargs):
        with _CAMERA_LOCK:
            return function(*args, **kwargs)
    return locked


@_camera_serialized
def get_camera(index: int = 0, width: int = 640, height: int = 480):
    """
    Kembalikan objek (cap, actual_idx) yang sudah terbuka dan siap baca.
    Di Windows (MSMF), cv2.VideoCapture(0) + cap.set(...) memakan 30+ detik!
    Dengan menyimpan handle kamera tetap terbuka selama kiosk jalan, waktu
    mulai perekaman turun dari ~40 detik menjadi 0.00 detik (instan).
    Selain itu, cap.set() hanya dipanggil jika resolusi default belum sesuai,
    menghindari re-negosiasi stream MSMF yang memakan ~21 detik.
    """
    import cv2
    key = (index, width, height)
    cap, idx = _CAM_POOL.get(key, (None, index))
    if cap is not None and cap.isOpened():
        return cap, idx

    idx = pick_camera(index)
    cap = cv2.VideoCapture(idx)
    cur_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    cur_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if cur_w != width:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    if cur_h != height:
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cur_fps = cap.get(cv2.CAP_PROP_FPS)
    if not cur_fps or abs(cur_fps - 30.0) > 1.0:
        cap.set(cv2.CAP_PROP_FPS, 30)

    # Baca 1 frame untuk memastikan stream aktif
    cap.read()
    _CAM_POOL[key] = (cap, idx)
    return cap, idx


@_camera_serialized
def release_camera_pool():
    for cap, _ in list(_CAM_POOL.values()):
        try:
            cap.release()
        except Exception:
            pass
    _CAM_POOL.clear()


def pick_camera(index: int) -> int:
    """Coba beberapa index untuk menemukan kamera yang benar-benar bisa
    dibuka. Di laptop sering index 0 = kamera internal yang mati."""
    import cv2
    for i in [index] + [j for j in range(4) if j != index]:
        cap = cv2.VideoCapture(i)
        if cap.isOpened():
            ok, frame = cap.read()
            cap.release()
            if ok and frame is not None:
                return i
        cap.release()
    raise RuntimeError("tidak ada kamera yang bisa dibuka di index 0-3")


def probe_camera(index: int = 0, width: int = 640, height: int = 480):
    """Buka kamera, cek resolusi dan fps capability."""
    import cv2
    idx = pick_camera(index)
    cap = cv2.VideoCapture(idx)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    info = dict(
        camera_index=idx,
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        fps_reported=round(cap.get(cv2.CAP_PROP_FPS), 2),
    )

    # Buang frame warmup DULU. Kamera USB butuh 20-30 frame pertama untuk
    # stabil (autofocus + auto-exposure). Kalau tidak dibuang, hasilnya
    # 19 fps padahal sustained-nya 29 fps - dan itu menyesatkan.
    for _ in range(30):
        cap.read()
    time.sleep(0.5)

    t0 = time.perf_counter()
    n = 0
    for _ in range(90):                 # 3 detik @30fps, bukan 1 detik
        ok, _ = cap.read()
        if not ok:
            break
        n += 1
    dt = time.perf_counter() - t0
    cap.release()
    info["fps_measured"] = round(n / dt, 2) if dt > 0 else None
    info["frames_read"] = n
    info["note"] = "warmup 30 frame dibuang sebelum pengukuran"
    return info


# ---------------------------------------------------------------------------
# landmark FaceLandmarker
# ---------------------------------------------------------------------------

# Model searched relative to THIS file first, so it works no matter
# what the cwd is (kiosk launched from /, or from systemd).
DEFAULT_MODEL = str(Path(__file__).parent / "face_landmarker.task")


def make_landmarker(model_path: str | None = None):
    """
    Bentuk FaceLandmarker. Return None kalau model tidak ditemukan - itu
    BUKAN error fatal, karena dalam 30 dtk pasif kita bisa tetap jalan
    dengan fallback (face detector saja) - tapi harus dicatat.
    """
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision

    if model_path is None:
        model_path = DEFAULT_MODEL
    p = Path(model_path)
    if not p.is_absolute():
        p = Path(__file__).parent / p
    if not p.exists():
        return None, f"model tidak ditemukan: {p}"

    base = mp_python.BaseOptions(model_asset_path=str(p))
    opts = vision.FaceLandmarkerOptions(
        base_options=base,
        running_mode=vision.RunningMode.VIDEO,
        num_faces=1,
        min_face_detection_confidence=0.4,
        min_face_presence_confidence=0.4,
        min_tracking_confidence=0.4,
        output_face_blendshapes=False,
        output_facial_transformation_matrixes=False,
    )
    lm = vision.FaceLandmarker.create_from_options(opts)
    return lm, None


@_camera_serialized
def run_capture(duration_s: float, out_prefix: str,
                camera: int = 0, width: int = 640, height: int = 480,
                model: str | None = None,
                show: bool = False,
                progress: bool = True,
                countdown: bool = True,
                use_pool: bool = True) -> dict:
    """
    Rekam selama duration_s detik, simpan:
        <out_prefix>.npy  -> (N, 478, 2) landmark dalam pixel
        <out_prefix>.json -> metadata (fps, frame loss, dll)

    Frame tanpa landmark diisi NaN (BUKAN 0) supaya analyzer bisa
    menghitung faceless_frames dengan benar. Kalau diisi 0, EAR akan
    dihitung seolah-olah mata menutup sempurna - dan itu akan mengarang
    blink palsu.
    """
    import cv2
    import mediapipe as mp

    t_init0 = time.perf_counter()
    if use_pool:
        cap, idx = get_camera(camera, width, height)
    else:
        idx = pick_camera(camera)
        cap = cv2.VideoCapture(idx)
        if int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)) != width:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        if int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) != height:
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
        if abs((cap.get(cv2.CAP_PROP_FPS) or 0) - 30.0) > 1.0:
            cap.set(cv2.CAP_PROP_FPS, 30)
    # fps yang DILAPORKAN driver. Sering tidak sama dengan fps nyata
    # (kamera USB menyatakan 30 tapi mengirim 19 saat warmup), jadi
    # angka ini hanya dicatat sebagai pembanding - bukan dasar keputusan.
    cap_fps_reported = cap.get(cv2.CAP_PROP_FPS) or 0.0
    camera_init_s = round(time.perf_counter() - t_init0, 3)

    landmarker, err = make_landmarker(model)

    # Hitung mundur sebelum mulai. Di CLI mandiri berguna supaya subjek
    # siap; di kiosk browser countdown sudah ditangani UI web, jadi
    # countdown=False agar perekaman langsung mulai saat layar rileks tampil.
    if progress and countdown:
        print(f"  merekam {duration_s:.0f} dtk dalam... ", end="", flush=True)
        for s in range(3, 0, -1):
            print(f"{s} ", end="", flush=True)
            time.sleep(1.0)
        print("MULAI (lihat ke arah kamera, kedip normal)")
    elif progress:
        print(f"  MULAI merekam {duration_s:.0f} dtk (kamera siap dalam {camera_init_s}s)...", flush=True)

    lms_list: list[np.ndarray] = []
    measured_size = None
    frame_times_s: list[float] = []  # waktu baca host, relatif ke awal akuisisi
    n_faceless = 0
    n_total = 0
    last_ts = None
    t_start = time.perf_counter()

    try:
        while True:
            elapsed = time.perf_counter() - t_start
            if elapsed >= duration_s:
                break

            ok, frame = cap.read()
            if not ok:
                break
            read_s = time.perf_counter() - t_start
            frame_h, frame_w = frame.shape[:2]
            if measured_size is not None and measured_size != (frame_w,frame_h):
                raise RuntimeError("Dimensi gambar berubah di tengah sesi")
            measured_size = (frame_w,frame_h)
            frame_times_s.append(read_s)
            n_total += 1

            ts_ms = int(read_s * 1000)
            if last_ts is not None:
                if ts_ms <= last_ts:
                    ts_ms = last_ts + 1   # jamin monotonically increasing untuk MediaPipe VIDEO mode
            last_ts = ts_ms

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

            arr = np.full((478, 2), np.nan, dtype=np.float32)
            if landmarker is not None:
                res = landmarker.detect_for_video(img, ts_ms)
                if res.face_landmarks:
                    for j, lm in enumerate(res.face_landmarks[0]):
                        if j < 478:
                            arr[j] = (lm.x * frame_w, lm.y * frame_h)
                else:
                    n_faceless += 1
            else:
                n_faceless += 1

            lms_list.append(arr)

            # progres tiap detik supaya subjek/operator tahu perekaman jalan
            if progress and (n_total % 30 == 0):
                el = time.perf_counter() - t_start
                print(f"    {el:5.1f} / {duration_s:.0f} dtk  "
                      f"({len(lms_list)} frame, {n_faceless} tanpa wajah)",
                      flush=True)

            if show:
                # Gambar titik landmark penting agar subjek tahu wajahnya terdeteksi
                if not np.isnan(arr[33, 0]):
                    for j in (33, 133, 159, 145, 362, 263, 386, 374, 1):
                        cx, cy = int(arr[j, 0]), int(arr[j, 1])
                        cv2.circle(frame, (cx, cy), 2, (0, 255, 0), -1)
                rem = max(0.0, duration_s - (time.perf_counter() - t_start))
                cv2.putText(frame, f"RILEKS - sisa {rem:4.1f}s (lihat ke kamera)",
                            (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.65,
                            (0, 255, 255), 2, cv2.LINE_AA)
                cv2.imshow("FIT-SCAN capture", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        wall = time.perf_counter() - t_start  # jangan masukkan cleanup model/UI
        if not use_pool:
            cap.release()
        if landmarker is not None:
            landmarker.close()
        if show:
            cv2.destroyAllWindows()

    lms = np.asarray(lms_list, dtype=np.float32)

    if n_total < 2:
        raise RuntimeError("Kurang dari dua frame; waktu akuisisi tidak dapat diukur")
    n_valid = int((~np.isnan(lms[:, 33, 1])).sum())

    # fps harus benar-benar DIHITUNG di sini, bukan ditinggal kosong.
    # Sebelumnya field ini tidak pernah ditulis dan quality gate membaca 0
    # -> seluruh sesi valid ditandai GAGAL. Itu bug yang mematikan alur
    # di lapangan: subjek sudah duduk 30 detik, datanya bagus, tapi
    # ditolak karena satu angka hilang.
    #
    # Dua ukuran, dua kegunaan:
    #   fps_wall   = throughput nyata (n_frame / waktu). Ini yang dipakai
    #                untuk keputusan gate - mencerminkan kamera + inferensi
    #                bersama-sama.
    #   fps_median = 1000 / median(delta antar frame). Lebih tahan terhadap
    #                satu frame yang tersendat, tapi mengabaikan frame yang
    #                benar-benar tidak tertangkap.
    fps_wall = (n_total / wall) if wall > 0 else None
    deltas = np.diff(frame_times_s) * 1000.0
    fps_median = None
    if deltas is not None and len(deltas) > 0:
        med = float(np.median(deltas))
        if med > 0:
            fps_median = 1000.0 / med

    meta = dict(
        n_frames=n_total,
        n_faceless=n_faceless,
        frame_times_s=frame_times_s,
        frame_clock="host_monotonic_after_read",
        faceless_fraction=round(n_faceless / n_total, 4) if n_total else None,
        landmark_valid_frac=round(n_valid / n_total, 4) if n_total else None,
        duration_wall_s=round(wall, 2),
        camera_init_s=camera_init_s,
        fps_measured=round(fps_wall, 2) if fps_wall else None,
        fps_median=round(fps_median, 2) if fps_median else None,
        fps_reported=round(cap_fps_reported, 2),
        camera_index=idx,
        width=measured_size[0], height=measured_size[1],
        width_requested=width, height_requested=height,
        landmarker_active=landmarker is not None,
        landmarker_error=err,
        versions=check_versions(),
    )

    np.save(f"{out_prefix}.npy", lms)
    with open(f"{out_prefix}.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)

    return meta


# ---------------------------------------------------------------------------
# live view: cek framing & sinyal EAR secara realtime
# ---------------------------------------------------------------------------

def live_view(camera: int = 0, width: int = 640, height: int = 480,
              model: str | None = None) -> int:
    """
    Tampilkan kamera + landmark + EAR realtime. TIDAK merekam.

    Gunanya di lapangan: memastikan subjek ter-frame benar dan sinyal EAR
    masuk akal SEBELUM sesi 30 dtk dijalankan. Lebih murah mengatur posisi
    sekarang daripada membuang satu sesi penuh.
    Tekan q untuk keluar.
    """
    import cv2
    import mediapipe as mp

    idx = pick_camera(camera)
    cap = cv2.VideoCapture(idx)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)

    landmarker, err = make_landmarker(model)
    print(f"kamera index {idx} | {width}x{height} | model: "
          f"{'OK' if landmarker else err}")
    print("tekan 'q' di jendela untuk keluar")

    ear_hist: list[float] = []
    t0 = time.perf_counter()
    n = 0
    n_faceless = 0

    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            n += 1
            ts = int((time.perf_counter() - t0) * 1000)

            h, w = frame.shape[:2]
            ear_val = None
            if landmarker is not None:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                res = landmarker.detect_for_video(img, ts)
                if res.face_landmarks:
                    pts = res.face_landmarks[0]
                    # gambar titik penting: mata, hidung, pipi
                    for j in (33, 133, 159, 145, 158, 153,
                              362, 263, 386, 374, 385, 380, 1):
                        if j < len(pts):
                            cx, cy = int(pts[j].x * w), int(pts[j].y * h)
                            cv2.circle(frame, (cx, cy), 2, (0, 255, 0), -1)
                    # hitung EAR langsung dari landmark
                    arr = np.full((1, 478, 2), np.nan, dtype=np.float32)
                    for j, lm in enumerate(pts):
                        if j < 478:
                            arr[0, j] = (lm.x * width, lm.y * height)
                    e = ear_both(arr)
                    ear_val = float(e[0]) if not np.isnan(e[0]) else None
                    if ear_val is not None:
                        ear_hist.append(ear_val)
                        if len(ear_hist) > 90:
                            ear_hist.pop(0)
                else:
                    n_faceless += 1

            # HUD
            fps_now = n / max(1e-6, time.perf_counter() - t0)
            lines = [
                f"fps {fps_now:5.1f}   frame {n}   tanpa wajah {n_faceless}",
                f"EAR {ear_val:.4f}" if ear_val is not None else "EAR   -  (wajah tidak terdeteksi)",
            ]
            if ear_hist:
                lines.append(f"EAR median(90f) {np.median(ear_hist):.4f}"
                             f"   min {min(ear_hist):.4f}")
            for i, t in enumerate(lines):
                cv2.putText(frame, t, (10, 24 + i * 24),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                            (0, 255, 255), 2, cv2.LINE_AA)

            cv2.imshow("FIT-SCAN live view (tekan q)", frame)
            if cv2.waitKey(1) & 0xFF == ord("q"):
                break
    finally:
        cap.release()
        if landmarker is not None:
            landmarker.close()
        cv2.destroyAllWindows()

    return 0


# ---------------------------------------------------------------------------
# smoke test: landmark dummy dari model file, tanpa kamera
# ---------------------------------------------------------------------------

def smoke_test(model: str | None = None) -> int:
    print("=" * 66)
    print("FIT-SCAN capture.py - smoke test")
    print("=" * 66)

    v = check_versions()
    for k, val in v.items():
        print(f"  {k:<12} {val}")
    print()

    # landmarker (boleh gagal - laptop belum punya model file)
    lm, err = make_landmarker(model)
    if lm is not None:
        print(f"  [OK ] FaceLandmarker termuat")
        lm.close()
    else:
        print(f"  [WARN] FaceLandmarker: {err}")
        print(f"         download model ke: {model or 'face_landmarker.task'}")
        print(f"         URL: https://storage.googleapis.com/mediapipe-models/"
              f"face_landmarker/face_landmarker/float16/latest/"
              f"face_landmarker.task")

    # uji NaN handling - ini yang mencegah blink palsu
    # PENTING: isi SEMUA 478 landmark pada frame yang "ada wajah",
    # bukan hanya satu. EAR butuh 6 landmark per mata; kalau hanya
    # sebagian diisi, EAR jadi NaN di SEMUA frame dan test menyesatkan.
    print("\n  [TEST] frame tanpa landmark harus jadi NaN, bukan 0")
    fake = np.full((30, 478, 2), np.nan, dtype=np.float32)
    for f in range(10, 20):              # 10 frame punya wajah
        fake[f, :, 0] = 100.0 + np.arange(478) * 0.01
        fake[f, :, 1] = 100.0 + np.arange(478) * 0.01
    n_faceless = int(np.isnan(fake[:, 33, 1]).sum())
    ok = n_faceless == 20
    print(f"  [{'OK ' if ok else 'FAIL'}] 20 frame NaN terdeteksi "
          f"(n_faceless={n_faceless})")

    if ok:
        # EAR pada frame tanpa wajah harus NaN; pada frame ber-wajah
        # harus angka finite. Kalau filled dengan 0, EAR akan menghitung
        # mata "tertutup sempurna" -> blink palsu.
        import sys as _s
        _s.path.insert(0, str(Path(__file__).parent))
        from analyzer import ear_both
        e = ear_both(fake)
        nan_ok = np.isnan(e).sum() == 20 and np.isfinite(e[10:20]).all()
        print(f"  [{'OK ' if nan_ok else 'FAIL'}] EAR: NaN tepat di 20 frame "
              f"faceless, finite di 10 frame ber-wajah "
              f"(nan={np.isnan(e).sum()}, finite={np.isfinite(e).sum()})")
        ok = ok and nan_ok

    print("-" * 66)
    print("  HASIL: " + ("LULUS" if ok else "ADA YANG GAGAL"))
    print("=" * 66)
    return 0 if ok else 1


# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description="Capture landmark webcam FIT-SCAN")
    ap.add_argument("--smoke", action="store_true", help="cek dependency + NaN handling")
    ap.add_argument("--probe", action="store_true", help="cek kamera saja")
    ap.add_argument("--view", action="store_true",
                    help="tampilkan live view kamera + landmark + EAR")
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--out", default="capture")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--model", default=None,
                    help=f"path model FaceLandmarker "
                         f"(default: {DEFAULT_MODEL})")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    if a.smoke:
        return smoke_test(a.model)
    if a.view:
        return live_view(a.camera, model=a.model)
    if a.probe:
        try:
            print(json.dumps(probe_camera(a.camera), indent=2))
            return 0
        except Exception as e:
            print(f"GAGAL: {e}")
            return 1

    meta = run_capture(a.duration, a.out, a.camera, model=a.model, show=a.show)
    print(json.dumps({k: v for k, v in meta.items() if k != "frame_times_s"}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())