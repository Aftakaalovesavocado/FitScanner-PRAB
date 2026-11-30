"""
FIT-SCAN - robustness test analyzer
====================================
Menguji analyzer terhadap kondisi lapangan nyata, bukan cuma data bersih.

Cakupan:
    A. Kondisi landmark (noise, kacamata, cahaya, baseline EAR)
    B. Frekuensi blink (jarang, sangat sering, nyaris tidak ada)
    C. FRAME TANPA WAJAH - celah, tepi, dan yang menutupi blink
       (ini kelas bug paling berbahaya: dulu satu frame faceless
        membuat SELURUH sesi jadi nol secara senyap)

Run: python test_robustness.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from analyzer import _synthetic_ear, _lms_from_ear, analyze

FPS = 30.0
N = 900


def run(name: str, blinks=None, inject_faceless=None, **kw):
    """
    Jalankan satu skenario.

    blinks          : daftar waktu blink (dtk)
    inject_faceless : callable(indices)->mask, slice, atau daftar index
                      yang dibikin NaN (wajah tidak terdeteksi)
    """
    at = blinks if blinks is not None else [3.0, 9.5, 16.0, 22.5, 28.0]
    series, truth = _synthetic_ear(N, FPS, at, **kw)

    lms = _lms_from_ear(series)
    mask = np.zeros(N, dtype=bool)
    if inject_faceless is not None:
        if callable(inject_faceless):
            mask = inject_faceless(np.arange(N))
        elif isinstance(inject_faceless, slice):
            mask[inject_faceless] = True
        else:
            mask[list(inject_faceless)] = True
        lms[mask, :] = np.nan

    # Ground truth: seluruh waktu tertutup yang di-plant, dibagi window
    # nominal. Analyzer membagi dengan window TERAMATI, jadi hasilnya
    # memang sedikit berbeda saat ada frame hilang - dan itu benar,
    # karena yang diukur hanya waktu yang benar-benar teramati.
    exp = 100.0 * sum(b["duration_s"] for b in truth) / (N / FPS)

    res = analyze(lms, FPS)
    return name, len(truth), res, exp, int(mask.sum())


rows = []

# --- A. kondisi landmark -------------------------------------------------
rows.append(run("baseline bersih"))
rows.append(run("noise / kacamata", sigma=0.020))
rows.append(run("cahaya redup", sigma=0.035))
rows.append(run("kelopak tutup separuh", closed=0.17))
rows.append(run("baseline EAR rendah", base=0.24))

# --- B. frekuensi blink --------------------------------------------------
# Tiga kasus di sini menjelaskan BATAS DESAIN, bukan sekadar lulus/gagal:
#   - blink jarang pada tingkat fisiologis (>=3 / 30 dtk = >=6/menit)
#     HARUS tetap menghasilkan PERCLOS, karena kelelahan menurunkan
#     frekuensi blink - subjek paling lelah justru punya blink paling sedikit
#   - di bawah 3 blink, level tertutup per subjek tidak bisa ditaksir dengan
#     andal, jadi PERCLOS = None + alasan (tidak boleh diam-diam jadi 0)
rows.append(run("blink jarang fisiologis (3)", blinks=[5.0, 15.0, 25.0]))
rows.append(run("blink sangat jarang (1)", blinks=[12.0]))
rows.append(run("nyaris tanpa blink", blinks=[20.0], dur_s=0.10))
rows.append(run("blink sangat sering", blinks=[1 + 1.5 * i for i in range(19)]))

# --- C. frame tanpa wajah (KELAS BUG KRITIS) -----------------------------
rows.append(run("faceless 5% tersebar",
                inject_faceless=lambda i: (i % 20) == 0))
rows.append(run("faceless 15% di awal", inject_faceless=slice(0, 135)))
rows.append(run("faceless 10% satu blok", inject_faceless=slice(400, 490)))
rows.append(run("faceless menutupi 1 blink",
                inject_faceless=slice(int(9.5 * FPS), int(10.2 * FPS))))

print("=" * 100)
print("FIT-SCAN analyzer - robustness test")
print("=" * 100)
print(f"{'kondisi':<28}{'blink':>7}{'blink':>7}{'exp_PERC':>10}"
      f"{'got_PERC':>10}{'err':>8}{'faceless':>10}  status")
print("-" * 100)

worst_err = 0.0
fails = 0
for name, exp_blink, res, exp_perc, n_faceless in rows:
    got_blink = res["blink_count"]
    got_perc = res["perclos_pct"]
    reason = res.get("perclos_flag", "")
    too_few = exp_blink < 3
    if got_perc is None:
        # None hanya SAH kalau memang < 3 blink (level tertutup tidak bisa
        # ditaksir). Selain itu, None = kegagalan.
        if too_few:
            st, gtxt, etxt = "OK(None)", "None", f"{reason[:18]}"
        else:
            err = float("inf")
            fails += 1
            st, gtxt, etxt = "NULL", "None", "nan"
    elif too_few and got_perc is not None:
        # Kasus ini TIDAK boleh lolos dengan angka
        err = abs(got_perc - exp_perc)
        fails += 1
        st, gtxt, etxt = "SPURIOUS", f"{got_perc:.3f}", f"{err:.3f}"
    else:
        err = abs(got_perc - exp_perc)
        worst_err = max(worst_err, err)
        cnt_ok = got_blink <= exp_blink + 1
        perc_ok = err < 0.8
        st = "OK" if (cnt_ok and perc_ok) else ("CNT" if not cnt_ok else "PERC")
        if st != "OK":
            fails += 1
        gtxt, etxt = f"{got_perc:.3f}", f"{err:.3f}"
    print(f"{name:<28}{exp_blink:>7}{got_blink:>7}{exp_perc:>10.3f}"
          f"{gtxt:>10}{etxt:>8}{n_faceless:>10}  {st}")

print("-" * 100)
print(f"PERCLOS error terburuk (kasus non-null): {worst_err:.3f} poin")
print(f"skenario gagal: {fails}")

# --- F. klasifikasi BLINK vs CLOSURE (microsleep) ------------------------
# Kasus nyata dari run user: 3 event tertutup, durasi rata-rata 4433 ms.
# Itu BUKAN blink. Sistem harus memisahkannya, bukan merata-ratakan.
print("\n" + "=" * 100)
print("KLASIFIKASI BLINK vs CLOSURE (kasus nyata: closure 4,4 dtk)")
print("=" * 100)

# 4 blink normal + 2 closure panjang (4,4 dtk), semua di dalam window 30 dtk
mix_blinks = [2.0, 5.0, 8.0, 11.0]
series, truth = _synthetic_ear(N, FPS, mix_blinks, dur_s=0.150)
mix_lms = _lms_from_ear(series)

# tanam 2 closure panjang secara manual pada EAR
for t_start in (16.0, 24.0):
    i0 = int(t_start * FPS)
    w = int(4.4 * FPS)
    series[i0:i0 + w] = 0.06
    mix_lms = _lms_from_ear(series)

res = analyze(mix_lms, FPS)
exp_blinks = len(mix_blinks)
got_blinks = res["blink_count"]
got_closures = res["closure_count"]
longest = res["closure_longest_ms"]

sub = [
    ("blink normal terhitung 4", got_blinks == exp_blinks, f"got={got_blinks}"),
    ("closure panjang terpisah (2)", got_closures == 2, f"got={got_closures}"),
    ("closure terpanjang ~4400 ms", longest > 4000, f"got={longest:.0f} ms"),
    ("blink_dur_mean hanya blink normal", res["blink_dur_mean_ms"] < 800,
     f"got={res['blink_dur_mean_ms']:.0f} ms (bukan 4433)"),
    ("PERCLOS tetap hitung semua waktu tertutup",
     res["perclos_pct"] is not None and res["perclos_pct"] > 20,
     f"got={res['perclos_pct']}%"),
    ("signal_notes menandai closure dominan",
     any("closure" in s for s in res.get("signal_notes", [])),
     f"{res.get('signal_notes')}"),
]
for label, ok, detail in sub:
    print(f"  [{'OK ' if ok else 'FAIL'}] {label:<44} {detail}")
    if not ok:
        fails += 1

# --- D. regresi eksplisit: satu frame faceless TIDAK mematikan sesi -------
print("\n" + "=" * 100)
print("REGRESI KRITIS: satu frame faceless tidak boleh membuat sesi jadi nol")
print("=" * 100)
series, truth = _synthetic_ear(N, FPS, [3.0, 9.5, 16.0, 22.5, 28.0])
lms = _lms_from_ear(series)
lms[500, :] = np.nan                       # SATU frame saja
res = analyze(lms, FPS)
subchecks = [
    ("PERCLOS tidak nol", res["perclos_pct"] not in (None, 0.0),
     f"perclos={res['perclos_pct']}"),
    ("blink tetap terdeteksi", res["blink_count"] > 0,
     f"blink={res['blink_count']}"),
    ("landmark_valid_frac dilaporkan",
     abs(res["landmark_valid_frac"] - (1 - 1 / N)) < 1e-3,
     f"{res['landmark_valid_frac']}"),
    ("faceless_frames dilaporkan", res["faceless_frames"] == 1,
     f"{res['faceless_frames']}"),
    ("window_valid_s dilaporkan", res["window_valid_s"] > 0,
     f"{res['window_valid_s']}"),
]
for label, ok, detail in subchecks:
    print(f"  [{'OK ' if ok else 'FAIL'}] {label:<40} {detail}")
    if not ok:
        fails += 1

# --- E. semua frame faceless -> None, bukan crash ------------------------
print("\n" + "=" * 100)
print("KASUS BATAS: semua frame faceless")
print("=" * 100)
res_all = analyze(np.full((N, 478, 2), np.nan, dtype=np.float32), FPS)
ok = res_all["perclos_pct"] is None and bool(res_all.get("note"))
print(f"  [{'OK ' if ok else 'FAIL'}] tidak crash, kembalikan None + catatan")
print(f"         note: {res_all.get('note')}")
if not ok:
    fails += 1

print("\n" + "-" * 100)
print("  HASIL: " + ("SEMUA SKENARIO LULUS" if fails == 0
                      else f"ADA {fails} YANG GAGAL"))
print("=" * 100)
sys.exit(0 if fails == 0 else 1)
