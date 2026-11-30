"""
FIT-SCAN - pipeline.py: satu perintah untuk seluruh validasi
============================================================
Menjalankan satu sesi lengkap dan mengeluarkan SATU baris JSON:

    1. quality gate   -> cek fps & apakah landmark bisa dideteksi
    2. capture        -> 30 dtk pasif (landmark)
    3. analyzer       -> PERCLOS, blink, pitch
    4. gabung         -> satu baris DB-ready

Yang INI yang dipakai saat validasi di laptop (D50 fase 1).
Di Pi (fase 2) pipeline yang sama dijalankan, hanya performanya berbeda
- dan itu sudah diuji lewat tabel graceful degradation.

TIGA HAL yang dijaga pipeline ini:
  - Absensi TIDAK disentuh di sini. Modul ini murni riset, terpisah dari
    absensi (D23/D42). Tidak ada akses ke tabel absensi.
  - Gagal di tengah jalan SELALU menghasilkan JSON dengan flag, tidak
    pernah crash diam-diam. fieldwork 50 orang tidak boleh berhenti
    karena satu subjek glare.
  - Setiap baris punya n_frames & fps_used sehingga analisis tahu
   venance-nya (data 30 dtk penuh vs terpotong).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))

import analyzer
import capture as capture_mod


# ---------------------------------------------------------------------------
# quality gate
# ---------------------------------------------------------------------------

# Ambang ini berasal dari analisis graceful degradation (D50):
# di 10 fps PERCLOS error = 2,5% dari ambang 10% -> masih memisahkan.
# Jadi 10 fps adalah batas BAWAH yang masih berguna, bukan batas bawah
# minimal untuk validasi.
FPS_MIN_VALID = 10.0
FPS_MIN_GOOD = 20.0
FACELESS_MAX = 0.30      # > 30% frame tanpa landmark = gate gagal


def resolve_fps(cap_meta: dict) -> tuple[float, str]:
    """
    Tentukan fps yang dipakai untuk keputusan gate, DAN catat dari mana
    angkanya datang.

    Kenapa pakai rantai fallback, bukan satu field:
        Sesi di mana subjek sudah duduk 30 detik tapi ditolak karena satu
        field metadata kosong adalah kegagalan yang tidak bisa diterima di
        lapangan. Jadi fps diturunkan dari data mentah yang PASTI ada
        (n_frames + duration) sebelum menyerah ke angka default.

    Urutan prioritas:
        1. fps_measured   - dihitung dari throughput nyata (paling benar)
        2. n/duration     - turunan, dipakai kalau field di atas kosong
        3. fps_median     - dari delta antar frame
        4. fps_reported   - klaim driver, paling tidak bisa dipercaya
        -> kalau semuanya kosong, kembalikan 0 + penanda agar gate GAGAL
           dengan pesan yang jujur (bukan diam-diam lolos).
    """
    fm = cap_meta.get("fps_measured")
    if fm and fm > 0:
        return float(fm), "fps_measured"

    n = cap_meta.get("n_frames")
    d = cap_meta.get("duration_wall_s")
    if n and d and d > 0:
        return float(n) / float(d), "n_frames/duration"

    fmed = cap_meta.get("fps_median")
    if fmed and fmed > 0:
        return float(fmed), "fps_median"

    fr = cap_meta.get("fps_reported")
    if fr and fr > 0:
        return float(fr), "fps_reported"

    return 0.0, "tidak_ada_sumber"


def analyze_capture(lms, meta):
    """Jalur tunggal kiosk/pipeline: jangan pakai FPS yang hanya dilaporkan driver."""
    fps, source = resolve_fps(meta)
    if not np.isfinite(fps) or fps <= 0 or source == 'fps_reported':
        raise ValueError('FPS aktual tidak tersedia untuk analisis')
    times = meta.get('frame_times_s')
    if meta.get('frame_clock') is not None and times is None:
        raise ValueError('Rekaman bertanda waktu tidak memiliki frame_times_s')
    result = analyzer.analyze(lms, fps=fps, fps_mean=fps, frame_times_s=times)
    result['fps_source'] = source
    return result


def quality_gate(cap_meta: dict) -> dict:
    """
    Putuskan apakah sesi ini layak dipakai untuk validasi.
    Gate gagal BUKAN berarti subjek ditolak - artinya data sesi ini
    diabaikan dan sesi diulang.
    """
    fps, fps_src = resolve_fps(cap_meta)
    fr = cap_meta.get("landmark_valid_frac", 1.0)

    issues = []
    if fps < FPS_MIN_VALID:
        issues.append(f"fps {fps:.1f} < {FPS_MIN_VALID} (sumber: {fps_src})")
    if fr < (1 - FACELESS_MAX):
        issues.append(f"landmark valid {100*fr:.0f}% < {100*(1-FACELESS_MAX):.0f}%")

    verdict = "BAIK" if (fps >= FPS_MIN_GOOD and not issues) else (
        "CUKUP" if not issues else "GAGAL")

    return dict(fps=round(fps, 2), fps_source=fps_src,
                landmark_valid_frac=fr,
                verdict=verdict, issues=issues)


# ---------------------------------------------------------------------------
# pipeline
# ---------------------------------------------------------------------------

def run_one_session(nim: str, session_id: str, duration_s: float = 30.0,
                    camera: int = 0, model: str | None = None,
                    keep_npy: bool = True, out_dir: str = "runs",
                    show: bool = False, progress: bool = True) -> dict:
    """
    Satu sesi = satu baris JSON. Tidak pernah melempar exception; kalau
    gagal, baris tetap ditulis dengan flag error supaya tidak hilang.
    """
    row = dict(
        nim=nim, session_id=session_id,
        t_start=time.strftime("%Y-%m-%dT%H:%M:%S"),
        valid=False,
        error=None,
    )
    out = Path(out_dir) / f"{session_id}_{nim or 'anon'}"
    out.parent.mkdir(parents=True, exist_ok=True)

    try:
        # --- 1. capture ------------------------------------------------
        prefix = str(out)
        meta = capture_mod.run_capture(duration_s, prefix, camera=camera,
                                       model=model, show=show,
                                       progress=progress)
        row["capture"] = meta

        # --- 2. quality gate -------------------------------------------
        gate = quality_gate(meta)
        row["gate"] = gate
        if gate["verdict"] == "GAGAL":
            row["error"] = f"gate gagal: {'; '.join(gate['issues'])}"
            row["valid"] = False
            return row

        # --- 3. analisis (Kanal 2) -------------------------------------
        lms = np.load(f"{prefix}.npy")
        stats = analyze_capture(lms, meta)

        # --- 4. gabung (D49: shape sama dengan tes_a.to_row) -----------
        row.update(stats)
        row["valid"] = bool(stats.get("n_frames", 0) > 0)
        row["n_frames"] = stats.get("n_frames")
        row["window_s"] = stats.get("window_s")

    except Exception as e:
        row["error"] = f"{type(e).__name__}: {e}"
        row["traceback"] = traceback.format_exc(limit=3)
        row["valid"] = False

    finally:
        # bersihkan npy kalau tidak diminta disimpan (bisa besar: 900x478x2 float)
        if not keep_npy:
            p = Path(f"{out}.npy")
            if p.exists():
                p.unlink()

    # tulis hasil ke json supaya tidak hilang
    with open(f"{out}.json", "w", encoding="utf-8") as fh:
        json.dump(row, fh, indent=2, default=float)

    return row


def _f(v, spec: str = "", dash: str = "-") -> str:
    """
    Format nilai untuk tampilan operator, tahan terhadap None.

    Tampilan operator TIDAK BOLEH crash. Sesi dengan PERCLOS None
    (misal semua frame faceless) tetap harus tercetak sebagai baris yang
    bisa dibaca, bukan traceback yang menghentikan seluruh sesi lapangan.
    """
    if v is None:
        return dash
    try:
        return format(v, spec) if spec else str(v)
    except (TypeError, ValueError):
        return str(v)


def print_row(row: dict) -> None:
    """Cetak satu baris yang enak dibaca operator."""
    g = row.get("gate", {}) or {}
    st = "VALID" if row.get("valid") else "INVALID"
    print(f"[{_f(st,'>7')}] {_f(row.get('session_id'),'>6')} "
          f"{_f(row.get('nim'),'>10')}  "
          f"fps={_f(g.get('fps'),'>6')} ({_f(g.get('fps_source'))})  "
          f"PERCLOS={_f(row.get('perclos_pct'),'>7')}%  "
          f"blink={_f(row.get('blink_rate_per_min'),'>6')}/mnt  "
          f"landmark={_f(g.get('landmark_valid_frac'))}  "
          f"faceless={_f(row.get('faceless_frames'))}")
    if row.get("error"):
        print(f"           error: {row['error']}")

    # Flag dan catatan HARUS terlihat operator. Sesi dengan PERCLOS yang
    # perlu diverifikasi tidak boleh lewat tanpa peringatan - kalau tidak,
    # kita kembali ke silent failure yang sama.
    pf = row.get("perclos_flag")
    if pf and pf != "ok":
        print(f"           PERCLOS flag: {pf}")
    df = row.get("diagnostic_flag")
    if df and df != "ok":
        print(f"           diagnosa    : {df}")
    for n in (row.get("signal_notes") or []):
        print(f"           catatan     : {n}")
    if row.get("closure_count"):
        print(f"           closure     : {row['closure_count']} event, "
              f"total {row.get('closure_total_ms')} ms, "
              f"terpanjang {row.get('closure_longest_ms')} ms")


# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description="Pipeline validasi FIT-SCAN")
    ap.add_argument("--nim", default="")
    ap.add_argument("--session", default="S01")
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--model", default=None)
    ap.add_argument("--out-dir", default="runs")
    ap.add_argument("--keep-npy", action="store_true",
                    help="simpan .npy (besar; untuk debug/analisis lanjutan)")
    ap.add_argument("--show", action="store_true",
                    help="tampilkan jendela preview kamera (tekan q untuk berhenti)")
    ap.add_argument("--quiet", action="store_true",
                    help="matikan hitung mundur & progres")
    ap.add_argument("--dry", action="store_true",
                    help="coba gate tanpa kamera (untuk cek konfigurasi)")
    a = ap.parse_args()

    if a.dry:
        # uji gate dengan angka simulasi, tanpa kamera
        for fps, fr, expect in [(30, 1.0, "BAIK"), (15, 0.95, "CUKUP"),
                                (8, 0.60, "GAGAL"), (25, 0.65, "GAGAL")]:
            g = quality_gate(dict(fps_measured=fps, landmark_valid_frac=fr))
            mark = "OK " if g["verdict"] == expect else "FAIL"
            print(f"  [{mark}] fps={fps:>3} landmark={fr:>4} -> "
                  f"{g['verdict']:<6} (harus {expect})"
                  + (f"  issues={g['issues']}" if g["issues"] else ""))
        return 0

    row = run_one_session(a.nim, a.session, a.duration, a.camera,
                          a.model, a.keep_npy, a.out_dir,
                          show=a.show, progress=not a.quiet)
    print_row(row)
    print()
    print(json.dumps(row, indent=2, default=float))
    return 0 if row.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())