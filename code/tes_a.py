"""
FIT-SCAN - Tes A (Choice Reaction Time): analisis RT
=====================================================
Bagian ini menyerap hasil trial dari static/tes_a.html dan menghitung
statistik yang dipakai untuk scoring.

PEMBAGIAN TANGGUNG JAWAB - penting untuk tidak salah baca kode ini:
    static/tes_a.html  -> stimulus, timing rAF, tangkap tombol
                          (WAJIB browser: hanya di sana onset frame-accurate)
    tes_a.py (file ini)-> bersihkan trial, statistik RT, integrasi metrik okular

TIMELINE YANG DIPAKAI (dari D22):
    20 trial, fixation jitter 1,0-2,6 dtk (mean 1,8), lapse 1500 ms
    -> 20 x (1,8 + ~0,30 + 0,15) = ~45 dtk
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import dataclass, field, asdict

import numpy as np

# ---------------------------------------------------------------------------
# konstanta protokol (satu sumber kebenaran, juga dibaca HTML via --emit-config)
# ---------------------------------------------------------------------------

N_TRIALS = 20
LAPSE_MS = 1500.0          # tanpa respons dalam waktu ini = lapse
ANTICIPATORY_MS = 100.0    # lebih cepat dari ini = satu langkah di depan, dibuang
FIX_MIN_S = 1.0
FIX_MAX_S = 2.6
FEEDBACK_MS = 150

COLORS = ("MERAH", "HIJAU", "BIRU", "KUNING")
POSITIONS = ("ATAS", "BAWAH", "KIRI", "KANAN")

# Tombol panel: A/S/D/F (home row). Karakter huruf kecil - handler di
# browser menormalkan dengan toLowerCase() supaya Caps Lock tidak mematikan
# panel diam-diam.
KEYMAP = {"a": "MERAH", "s": "KUNING", "d": "HIJAU", "f": "BIRU"}


# ---------------------------------------------------------------------------
# model trial
# ---------------------------------------------------------------------------


@dataclass
class Trial:
    index: int
    onset_ms: float | None = None      # rAF onset, timebase performance.now()
    resp_ms: float | None = None       # performance.now() saat tombol ditekan
    stim_color: str | None = None
    stim_position: str | None = None
    resp_color: str | None = None
    rt_ms: float | None = None
    correct: bool | None = None
    lapse: bool = False
    flag: str = ""                     # anticipatory / correct / error / lapse
    # Cap waktu CLOCK_MONOTONIC Pi untuk audit panel. Tidak dipakai menghitung
    # RT: RT memakai timebase browser (onset & resp_ms). Wajib ada sebagai field
    # karena rekaman mode panel menyimpannya; tanpa ini Trial(**t) gagal dan
    # SELURUH kanal Tes A dibuang walau 20 trial-nya lengkap.
    panel_pi_ms: float | None = None

    def compute(self) -> "Trial":
        """Turunkan rt_ms dan correct dari field mentah."""
        self.rt_ms, self.correct, self.lapse, self.flag = None, None, False, ""
        def finite_number(value):
            return (isinstance(value, (int, float)) and not isinstance(value, bool)
                    and math.isfinite(value))

        if self.onset_ms is None:
            self.flag = "no_onset"
            return self
        if (not finite_number(self.onset_ms) or self.onset_ms < 0
                or not isinstance(self.index, int) or isinstance(self.index, bool)
                or self.index < 0 or self.stim_color not in COLORS
                or (self.resp_ms is not None and
                    (not finite_number(self.resp_ms) or self.resp_ms < 0
                     or self.resp_color not in COLORS))
                or (self.resp_ms is None and self.resp_color is not None)):
            self.flag = "invalid"
            return self
        if self.resp_ms is None:
            self.rt_ms = None
            self.lapse = True
            self.correct = False
            self.flag = "lapse"
            return self

        self.rt_ms = self.resp_ms - self.onset_ms
        self.correct = (self.resp_color == self.stim_color)
        if self.rt_ms < ANTICIPATORY_MS:
            self.flag = "anticipatory"
        elif self.correct:
            self.flag = "correct"
        else:
            self.flag = "error"
        return self


@dataclass
class Session:
    nim: str = ""
    session_id: str = ""
    # offset performance.now() -> time.time() epoch, diukur saat start
    clock_offset_ms: float = 0.0
    fps_mean: float = 30.0
    trials: list[Trial] = field(default_factory=list)
    # metrik okular untuk window yang sama (dari analyzer.py)
    ocular: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "Session":
        s = cls(
            nim=d.get("nim", ""),
            session_id=d.get("session_id", ""),
            clock_offset_ms=d.get("clock_offset_ms", 0.0),
            fps_mean=d.get("fps_mean", 30.0),
            ocular=d.get("ocular", {}) or {},
        )
        for t in d.get("trials", []):
            s.trials.append(Trial(**t).compute())
        return s

    def to_dict(self) -> dict:
        d = asdict(self)
        d["trials"] = [asdict(t) for t in self.trials]
        return d


# ---------------------------------------------------------------------------
# pembersihan trial
# ---------------------------------------------------------------------------


def clean(trials: list[Trial]) -> dict:
    """
    Pisahkan trial ke kelompok yang layak dan tidak layak.

    ATURAN PENTING yang sering dilanggar di analisis RT:

        RT lambat BUKAN outlier. Dalam literatur RT, RT lambat biasanya
        nyata - mencerminkan lapse of attention. Justru itu sinyal yang
        dicari pada Tes A. Memangkas RT lambat (misal dengan Tukey) akan
        MENGHAPUS justru sinyal kelelahan dan membuat variabilitas
        kelihatan kecil.

        Yang dibuang hanya RT ter-anticipatory (<100 ms): subjek menekan
        sebelum stimulus selesai tampil, jadi tidak mengukur apa pun.

    Lapse TIDAK diberi RT substitusi 1500 ms. Memperlakukan lapse sebagai
    "RT = 1500" membuat rata-rata bias ke atas. Lapse dihitung sebagai
    EVENT (lapse rate), dan RT dihitung hanya dari trial yang punya
    respons. Keduanya dilaporkan terpisah.
    """
    out = dict(
        n_total=len(trials),
        n_anticipatory=0, n_lapse=0, n_error=0,
        n_correct=0, n_clean=0, n_invalid=0,
    )
    rt_all: list[float] = []
    rt_correct: list[float] = []
    by_index: list[tuple[int, float]] = []

    for t in trials:
        t.compute()
        if t.flag in ("invalid", "no_onset"):
            out["n_invalid"] += 1
            continue
        if t.flag == "anticipatory":
            out["n_anticipatory"] += 1
            continue
        if t.lapse:
            out["n_lapse"] += 1
            continue
        if t.rt_ms is None:
            continue

        out["n_clean"] += 1
        rt_all.append(t.rt_ms)
        by_index.append((t.index, t.rt_ms))
        if t.correct:
            out["n_correct"] += 1
            rt_correct.append(t.rt_ms)
        else:
            out["n_error"] += 1

    out["rt_list_ms"] = [round(v, 2) for v in rt_all]
    out["rt_correct_list_ms"] = [round(v, 2) for v in rt_correct]
    out["_by_index"] = by_index
    return out


# ---------------------------------------------------------------------------
# statistik RT
# ---------------------------------------------------------------------------


def _slope(xs: list[float], ys: list[float]) -> float:
    """Kemiringan OLS y pada x. Return nan bila tidak cukup titik."""
    if len(xs) < 3:
        return float("nan")
    x = np.asarray(xs, dtype=float)
    y = np.asarray(ys, dtype=float)
    if np.allclose(x, x[0]):
        return float("nan")
    return float(np.polyfit(x, y, 1)[0])


def rt_stats(c: dict) -> dict:
    """
    Statistik RT. IQR adalah metrik UTAMA proyek ini (D12) karena noise-nya
    terkecil dan efek relatifnya terbesar dibanding median RT.
    """
    rt = np.asarray(c["rt_list_ms"], dtype=float)
    n = c["n_total"]
    res: dict = dict(
        n_total=n,
        n_clean=c["n_clean"],
        n_anticipatory=c["n_anticipatory"],
        n_lapse=c["n_lapse"],
        n_error=c["n_error"],
        n_correct=c["n_correct"],
        n_invalid=c["n_invalid"],
        rt_basis="all_nonanticipatory_responses_including_errors",
        rt_correct_median_ms=None,
        rt_correct_iqr_ms=None,
        lapse_rate=round(c["n_lapse"] / n, 4) if n else None,
        error_rate=round(c["n_error"] / c["n_clean"], 4) if c["n_clean"] else None,
    )

    correct = c["rt_correct_list_ms"]
    if len(correct) >= 3:
        q1c, q3c = np.percentile(correct, [25, 75])
        res["rt_correct_median_ms"] = round(float(np.median(correct)), 2)
        res["rt_correct_iqr_ms"] = round(float(q3c - q1c), 2)

    if len(rt) < 3:
        res["valid"] = False
        res["reason"] = f"hanya {len(rt)} trial valid (butuh >= 3)"
        return res

    q1, q3 = np.percentile(rt, [25, 75])
    res.update(
        valid=True,
        rt_median_ms=round(float(np.median(rt)), 2),
        rt_mean_ms=round(float(rt.mean()), 2),
        rt_q1_ms=round(float(q1), 2),
        rt_q3_ms=round(float(q3), 2),
        rt_iqr_ms=round(float(q3 - q1), 2),
        rt_sd_ms=round(float(rt.std(ddof=1)), 2),
        rt_mad_ms=round(float(np.median(np.abs(rt - np.median(rt)))), 2),
        rt_min_ms=round(float(rt.min()), 2),
        rt_max_ms=round(float(rt.max()), 2),
    )

    # drift: regresi RT terhadap nomor trial. Proxi beban kognitif menurun,
    # dan satu-satunya metrik Tes A yang menangkap "menurunnya performa",
    # bukan hanya kecepatan mutlak.
    idx = np.asarray([i for i, _ in c["_by_index"]], dtype=float)
    vals = np.asarray([v for _, v in c["_by_index"]], dtype=float)
    res["rt_drift_ms_per_trial"] = round(_slope(idx.tolist(), vals.tolist()), 3)

    # IQR / median - rasio tanpa dimensi, berguna lintas subyek
    res["rt_iqr_over_median"] = (
        round(res["rt_iqr_ms"] / res["rt_median_ms"], 4)
        if res["rt_median_ms"] else None
    )

    return res


# ---------------------------------------------------------------------------
# integrasi dengan metrik okular (untuk analisis korelasi)
# ---------------------------------------------------------------------------


def pair_with_ocular(stats: dict, ocular: dict) -> dict:
    """
    Tempelkan metrik okular ke blok statistik RT untuk analisis korelasi.

    Yang hanya bisa dihitung dari trial:
        median/IQR/drift  -> dari tes A (Kanal 1)
    Yang hanya bisa dari analyzer:
        PERCLOS, blink   -> dari analyzer (Kanal 2)
    """
    merged = dict(stats)
    for k in ("perclos_pct", "blink_rate_per_min", "blink_dur_mean_ms",
              "pitch_median_deg", "pitch_std_deg", "faceless_frames",
              "ear_median", "landmark_valid_frac", "fps_used"):
        if k in ocular:
            merged[k] = ocular[k]
    return merged


# ---------------------------------------------------------------------------
# pelaporan satu baris SQLite
# ---------------------------------------------------------------------------


def to_row(stats: dict, ocular: dict, nim: str = "", session_id: str = "",
           fps_mean: float = 30.0) -> dict:
    """Ratakan jadi satu dict - bentuk yang sama dengan analyzer.analyze()."""
    row = dict(
        nim=nim,
        session_id=session_id,
        fps_mean=round(float(fps_mean), 2),
    )
    row.update(stats)
    for k in ("perclos_pct", "blink_rate_per_min", "blink_dur_mean_ms",
              "pitch_median_deg", "pitch_std_deg", "faceless_frames",
              "landmark_valid_frac"):
        if k in ocular:
            row[k] = ocular[k]
    row.pop("_by_index", None)
    row.pop("rt_list_ms", None)
    return row


def emit_config() -> dict:
    """
    Konfigurasi protokol untuk dibaca HTML, supaya tidak ada dua sumber
    kebenaran antara Python dan browser.
    """
    return dict(
        n_trials=N_TRIALS,
        lapse_ms=LAPSE_MS,
        anticipatory_ms=ANTICIPATORY_MS,
        fix_min_s=FIX_MIN_S,
        fix_max_s=FIX_MAX_S,
        feedback_ms=FEEDBACK_MS,
        colors=list(COLORS),
        positions=list(POSITIONS),
        keymap=KEYMAP,
    )


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------


def _mk_rt(med: float, spread: float, n: int, seed: int,
           lapse_p: float = 0.0, anticipatory_p: float = 0.0,
           drift: float = 0.0) -> list[Trial]:
    """Bangun trial sintetis dengan RT berdistribusi kira-rata lognormal."""
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        t = Trial(index=i, onset_ms=float(i * 2000), stim_color="MERAH")
        r = float(rng.lognormal(mean=math.log(med), sigma=spread, size=1)[0])
        r += drift * i
        if rng.random() < lapse_p:
            t.resp_ms = None
            t.lapse = True
        elif rng.random() < anticipatory_p:
            t.resp_ms = t.onset_ms + float(rng.uniform(40, 95))
            t.resp_color = "MERAH"
            t.stim_color = "MERAH"
        else:
            t.resp_ms = t.onset_ms + r
            t.stim_color = "MERAH"
            t.resp_color = "MERAH"
        t.stim_position = "ATAS"
        out.append(t.compute())
    return out


def selftest(verbose: bool = True) -> int:
    checks: list[tuple[str, bool, str]] = []

    def chk(name, got, exp, tol):
        good = abs(got - exp) <= tol
        checks.append((name, good, f"got={got:.4g} exp={exp:.4g} tol={tol}"))
        return good

    # --- 1. median pada data tanpa gangguan
    tr = _mk_rt(med=300.0, spread=0.15, n=20, seed=1)
    s = rt_stats(clean(tr))
    chk("median RT (ms)", s["rt_median_ms"], 300.0, 25.0)
    chk("jumlah trial valid", s["n_clean"], 20, 0)

    # --- 2. RT lambat harus TIDAK dibuang (guard regresi)
    tr2 = _mk_rt(med=300.0, spread=0.15, n=20, seed=2)
    tr2[5].onset_ms = 10_000.0
    tr2[5].resp_ms = 10_800.0
    tr2[5].compute()
    s2 = rt_stats(clean(tr2))
    checks.append((
        "RT lambat 800 ms TIDAK dibuang",
        s2["n_clean"] == 20 and s2["rt_max_ms"] > 700,
        f"n_clean={s2['n_clean']} max={s2['rt_max_ms']}"))

    # --- 3. anticipatory dibuang
    tr3 = _mk_rt(med=300.0, spread=0.15, n=20, seed=3, anticipatory_p=0.25)
    s3 = rt_stats(clean(tr3))
    checks.append((
        "anticipatory dibuang",
        s3["n_anticipatory"] > 0 and s3["n_clean"] + s3["n_anticipatory"] == 20,
        f"ant={s3['n_anticipatory']} clean={s3['n_clean']}"))

    # --- 4. lapse = event, bukan RT 1500
    tr4 = _mk_rt(med=300.0, spread=0.15, n=20, seed=4, lapse_p=0.30)
    s4 = rt_stats(clean(tr4))
    checks.append((
        "lapse dihitung sebagai rate, bukan RT substitusi",
        s4["n_lapse"] > 0 and s4["rt_max_ms"] < LAPSE_MS,
        f"lapse={s4['n_lapse']} rt_max={s4['rt_max_ms']} (harus < {LAPSE_MS})"))

    # --- 5. drift terdeteksi
    tr5 = _mk_rt(med=300.0, spread=0.10, n=20, seed=5, drift=6.0)
    s5 = rt_stats(clean(tr5))
    checks.append((
        "drift positif terdeteksi",
        s5["rt_drift_ms_per_trial"] > 3.0,
        f"drift={s5['rt_drift_ms_per_trial']}"))

    # --- 6. IQR naik saat spread naik (sinyal utama proyek)
    lo = rt_stats(clean(_mk_rt(300, 0.10, 20, seed=6)))
    hi = rt_stats(clean(_mk_rt(300, 0.28, 20, seed=6)))
    checks.append((
        "IQR naik monoton saat spread naik",
        hi["rt_iqr_ms"] > lo["rt_iqr_ms"] * 1.4,
        f"lo={lo['rt_iqr_ms']} hi={hi['rt_iqr_ms']}"))

    # --- 7. terlalu sedikit trial -> invalid, bukan crash
    s7 = rt_stats(clean(tr[:2]))
    checks.append((
        "<3 trial ditandai invalid",
        s7.get("valid") is False,
        f"valid={s7.get('valid')}"))

    # --- 8. integrasi metrik okular
    merged = pair_with_ocular(s5, dict(perclos_pct=8.3, blink_rate_per_min=14.2))
    checks.append((
        "metrik okular tertempel",
        merged.get("perclos_pct") == 8.3 and "rt_iqr_ms" in merged,
        f"perclos={merged.get('perclos_pct')} iqr={merged.get('rt_iqr_ms')}"))

    # --- 9. row SQLite tidak bocor key internal
    row = to_row(s5, dict(perclos_pct=8.3), nim="0000000", session_id="S01")
    checks.append((
        "to_row bersih (tanpa key internal)",
        "_by_index" not in row and "rt_list_ms" not in row and row["nim"] == "0000000",
        f"keys={len(row)} nim={row.get('nim')}"))

    # --- 10. config konsisten dengan konstanta modul
    cfg = emit_config()
    checks.append((
        "config HTML <-> Python konsisten",
        cfg["n_trials"] == N_TRIALS and cfg["lapse_ms"] == LAPSE_MS
        and len(cfg["colors"]) == 4 and len(cfg["keymap"]) == 4,
        f"n={cfg['n_trials']} lapse={cfg['lapse_ms']}"))

    ok = True
    if verbose:
        print("=" * 68)
        print("FIT-SCAN Tes A - selftest analisis RT")
        print("=" * 68)
        for name, good, detail in checks:
            ok &= good
            print(f"  [{'OK ' if good else 'FAIL'}] {name:<48} {detail}")
        print("-" * 68)
        print("  demo statistics (seed 1, 20 trial, median 300 ms):")
        print(f"    median={s['rt_median_ms']} ms   IQR={s['rt_iqr_ms']} ms"
              f"   IQR/med={s['rt_iqr_over_median']}")
        print(f"    drift={s['rt_drift_ms_per_trial']} ms/trial   "
              f"lapse_rate={s['lapse_rate']}   error_rate={s['error_rate']}")
        print("-" * 68)
        print("  HASIL: " + ("SEMUA CHECK LULUS" if ok else "ADA YANG GAGAL"))
        print("=" * 68)

    return 0 if ok else 1


# ---------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description="Analisis RT Tes A FIT-SCAN")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--input", help="path JSON hasil static/tes_a.html")
    ap.add_argument("--emit-config", action="store_true",
                    help="cetak konfigurasi protokol untuk HTML")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if a.emit_config:
        print(json.dumps(emit_config(), indent=2))
        return 0
    if a.input:
        with open(a.input, encoding="utf-8") as fh:
            sess = Session.from_dict(json.load(fh))
        stats = rt_stats(clean(sess.trials))
        ocular = sess.ocular or {}
        if ocular:
            stats = pair_with_ocular(stats, ocular)
        print(json.dumps(to_row(stats, ocular, sess.nim, sess.session_id,
                                sess.fps_mean), indent=2))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())