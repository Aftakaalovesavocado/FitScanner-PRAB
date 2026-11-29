"""Read-only public projection and acquisition audit of FIT-SCAN records.

Never rewrite historical rows. Unknown metrics stay null; legacy all-response
RT must not be relabelled as correct-only RT. This is NOT a health verdict.
"""
from __future__ import annotations

import math
import json
import csv
import io
import re
from pathlib import Path
import scoring

_DEFAULT_CONFIG = object()

RT_METRICS = ("n_total", "n_clean", "n_correct", "n_error", "n_lapse",
              "n_anticipatory", "rt_median_ms", "rt_iqr_ms",
              "rt_correct_median_ms", "rt_correct_iqr_ms")
EYE_METRICS = ("perclos_pct", "blink_count", "blink_rate_per_min", "closure_count")
METRICS = RT_METRICS + EYE_METRICS + ("fps", "landmark_valid_frac", "elapsed_s")
RT_BASIS = "all_nonanticipatory_responses_including_errors"


def development(row: dict) -> bool:
    """Infer development without changing the original test_run flag."""
    return any(row.get(key) is not None and row.get(key) is not False
               for key in ("test_run", "development")) or any(
        str(row.get(key) or "").strip().upper().startswith("TEST")
        for key in ("nim", "session_id"))


def finite(value):
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value))
    except OverflowError:
        return False


def json_safe(value):
    """Standard JSON only: undefined numeric outputs become null, never NaN."""
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def public_warning(value) -> str:
    """Keep diagnostic meaning but redact local paths from exception text."""
    text = str(value)
    text = re.sub(r"(['\"])(?:[A-Za-z]:[/\\]|/|\\\\)[^'\"]*\1", "[lokasi disembunyikan]", text)
    return re.sub(r"(?<![\w])(?:[A-Za-z]:[/\\]|/|\\\\)[^\s,;\)]+",
                  "[lokasi disembunyikan]", text)


def public_result(row: dict, record_id: str, *, config=_DEFAULT_CONFIG) -> dict:
    """Stable, allowlisted frontend/CSV contract; no raw trials or paths."""
    metrics = {key: row.get("tes_a_" + key) for key in RT_METRICS}
    metrics.update({key: row.get("eye_" + key) for key in EYE_METRICS})
    metrics.update(fps=row.get("eye_fps", row.get("eye_fps_used")),
                   landmark_valid_frac=row.get("eye_landmark_valid_frac"),
                   elapsed_s=row.get("elapsed_s"))
    malformed = [key for key, value in metrics.items() if value is not None and not finite(value)]
    metrics = {key: value if finite(value) else None for key, value in metrics.items()}
    legacy = row.get("schema_version") != 2
    dev = development(row)
    warnings = ["Definisi n_clean: semua respons non-anticipatory, termasuk jawaban salah; "
                "RT lama bukan correct-only."]
    if legacy:
        warnings.append("Rekaman legacy: metrik correct-only yang tidak tersimpan tidak dapat dipastikan.")
    if dev and row.get("test_run") is not True:
        warnings.append("Penanda pengembangan/TEST atau flag ambigu; test_run historis tidak true.")
    critical = [f"Metrik {key} bukan angka finite yang valid." for key in malformed]
    optional = {"n_correct", "rt_correct_median_ms", "rt_correct_iqr_ms",
                "blink_count", "blink_rate_per_min", "closure_count", "elapsed_s"}
    for key, value in metrics.items():
        if value is None:
            message = f"Metrik {key} hilang, null, atau nonfinite; bukan nol."
            warnings.append(message)
            if key not in optional:
                critical.append(message)
        elif value < 0 or ((key.startswith("n_") or key.endswith("_count")) and value != int(value)):
            critical.append(f"Metrik {key} di luar rentang/jumlah bukan bilangan bulat.")
    for key, maximum in (("perclos_pct", 100), ("landmark_valid_frac", 1)):
        if metrics[key] is not None and metrics[key] > maximum:
            critical.append(f"Metrik {key} melebihi {maximum}.")
    if metrics["fps"] is not None and metrics["fps"] < 10:
        critical.append("fps di bawah batas akuisisi 10 fps.")
    if metrics["landmark_valid_frac"] is not None and metrics["landmark_valid_frac"] < 0.7:
        critical.append("landmark_valid_frac di bawah batas akuisisi 0.7.")
    if metrics["n_clean"] is not None and metrics["n_clean"] < 3:
        critical.append("n_clean kurang dari 3 respons.")
    for key in ("n_clean", "n_correct", "n_error", "n_lapse", "n_anticipatory"):
        if metrics[key] is not None and metrics["n_total"] is not None and metrics[key] > metrics["n_total"]:
            critical.append(f"Jumlah tidak konsisten: {key} > n_total.")
    for key in ("n_error", "n_correct"):
        if metrics[key] is not None and metrics["n_clean"] is not None and metrics[key] > metrics["n_clean"]:
            critical.append(f"Jumlah tidak konsisten: {key} > n_clean.")
    if all(metrics[k] is not None for k in ("n_clean", "n_correct", "n_error")):
        if metrics["n_clean"] != metrics["n_correct"] + metrics["n_error"]:
            critical.append("Jumlah tidak konsisten: n_clean != n_correct + n_error.")
    counts = ("n_clean", "n_lapse", "n_anticipatory")
    invalid = row.get("tes_a_n_invalid")
    if invalid is not None and (not finite(invalid) or invalid < 0 or invalid != int(invalid)):
        critical.append("Jumlah n_invalid tidak valid.")
    if all(metrics[k] is not None for k in counts + ("n_total",)):
        subtotal = sum(metrics[k] for k in counts)
        if subtotal > metrics["n_total"] or (finite(invalid) and subtotal + invalid != metrics["n_total"]):
            critical.append("Jumlah tidak konsisten: n_total != n_clean + n_lapse + n_anticipatory + n_invalid.")
        elif invalid is None and subtotal != metrics["n_total"]:
            warnings.append("Jumlah trial tidak lengkap; n_invalid historis tidak tersedia.")
    if finite(invalid) and invalid > 0:
        warnings.append(f"Ada {invalid} trial invalid (waktu/warna/onset tidak valid).")
    for key in ("error", "eye_error", "tes_a_reason", "invalid_reason"):
        if row.get(key):
            critical.append(f"{key}: {row[key]}")
    gate = row.get("eye_gate_verdict")
    if gate not in ("BAIK", "CUKUP"):
        critical.append(f"Gate akuisisi okular: {gate or 'tidak tersedia'}.")
    for key in ("eye_signal_notes", "eye_gate_issues"):
        notes = row.get(key) or []
        warnings.extend(str(note) for note in (notes if isinstance(notes, list) else [notes]))
    for key in ("eye_diagnostic_flag", "eye_perclos_flag"):
        if row.get(key) and row[key] != "ok":
            warnings.append(f"{key}: {row[key]}")
    if row.get("tes_a_rt_basis") not in (None, RT_BASIS):
        warnings.append("Definisi rt_basis tidak dikenal; periksa protokol rekaman.")
    if row.get("tes_a_valid") is False:
        critical.append("Tes A ditandai tidak valid oleh analisis asli.")
    if row.get("valid") is not True:
        critical.append("Rekaman tidak memiliki flag valid=true.")
    valid = row.get("valid") is True and not critical
    if row.get("valid") is True and critical:
        warnings.append("Flag valid historis tidak sesuai audit akuisisi; berkas asli tidak diubah.")
    warnings = list(dict.fromkeys(public_warning(warning) for warning in warnings + critical))
    label = "Akuisisi tidak layak" if not valid else (
        "Akuisisi dengan catatan" if len(warnings) > 1 or gate == "CUKUP" else "Akuisisi layak")
    def text(key):
        value = row.get(key)
        return value if isinstance(value, str) else None
    score = scoring.evaluate(row, valid, scoring.load_config() if config is _DEFAULT_CONFIG else config)
    return dict(record_id=record_id, session_id=text("session_id"), nim=text("nim"),
                participant_id=text("participant_id"), participant_name=text("participant_name"),
                saved_at=text("saved_at"), development=dev, legacy=legacy,
                valid=valid, quality_label=label, warnings=warnings, metrics=metrics, scoring=score)


def _read_raw(runs: Path, record_id: str) -> dict:
    """Read only a direct session basename; never follow paths or symlinks."""
    if (not isinstance(record_id, str) or not record_id.startswith("session_")
            or not record_id.endswith(".json") or any(c in record_id for c in '/\\:\x00')
            or Path(record_id).name != record_id):
        raise ValueError("Nama rekaman tidak valid.")
    root = runs.resolve()
    path = root / record_id
    if path.is_symlink() or path.resolve().parent != root:
        raise ValueError("Nama rekaman tidak valid.")
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise FileNotFoundError("Rekaman tidak ditemukan.") from None
    except (OSError, ValueError):
        raise ValueError("Rekaman tidak dapat dibaca atau JSON tidak valid.") from None
    if not isinstance(row, dict):
        raise ValueError("Rekaman JSON harus berupa objek.")
    return row


def _projections(runs: Path, config) -> tuple:
    results, errors = [], []
    for path in sorted(runs.glob("session_*.json")):
        try:
            results.append(public_result(_read_raw(runs, path.name), path.name, config=config))
        except (ValueError, OSError) as exc:
            errors.append({"record_id": path.name, "error": str(exc)})
    return results, errors


def read_record(runs: Path, record_id: str) -> dict:
    config = scoring.load_config()
    row = _read_raw(runs, record_id)
    result = public_result(row, record_id, config=config)
    candidates, _ = _projections(runs, config)
    if result["scoring"]["status"] == "scored":
        result["scoring"]["trend"] = scoring.trend_for(result, candidates)
    return result


def list_results(runs: Path) -> dict:
    # One config snapshot per request; history remains untouched.
    results, errors = _projections(runs, scoring.load_config())
    for result in results:
        if result["scoring"]["status"] == "scored":
            result["scoring"]["trend"] = scoring.trend_for(result, results)
    results.sort(key=lambda result: (result["saved_at"] or "", result["record_id"]), reverse=True)
    return {"results": results, "total": len(results), "errors": errors}


def export_csv(results: list[dict]) -> str:
    """Export the exact public projection, including acquisition/test flags."""
    output = io.StringIO(newline="")
    base_fields = ("record_id", "session_id", "nim", "participant_id", "participant_name", "saved_at", "development", "legacy",
                   "valid", "quality_label", "warnings")
    score_fields = ("score", "scoring_mode", "scoring_status", "scoring_status_label", "scoring_reason", "calibration_id",
                    "trend_score", "trend_status", "trend_n_sessions", "trend_required_sessions", "trend_reason")
    fields = base_fields + METRICS + score_fields
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for result in results:
        row = {key: result[key] for key in base_fields}
        row.update(result["metrics"])
        score = result["scoring"]
        row.update(score=score["score"], scoring_mode=score.get("mode", "unknown"), scoring_status=score["status"], scoring_status_label=score["status_label"],
                   scoring_reason=score["reason"], calibration_id=score["calibration_id"])
        row.update({"trend_" + key: score["trend"][key]
                    for key in ("score", "status", "n_sessions", "required_sessions", "reason")})
        row["warnings"] = json.dumps(row["warnings"], ensure_ascii=False)
        for key, value in row.items():
            if isinstance(value, str) and (value.lstrip().startswith(("=", "+", "-", "@"))
                                          or value.startswith(("\t", "\r", "\n"))):
                row[key] = "'" + value
        writer.writerow(row)
    return output.getvalue()
