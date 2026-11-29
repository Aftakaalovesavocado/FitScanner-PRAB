"""Fail-closed, read-only score projections. Never persist or rewrite history."""
from __future__ import annotations

import json
import math
import hashlib
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("scoring_config.json")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate configuration key")
        result[key] = value
    return result


def load_config(path=None):
    try:
        config = json.loads(Path(path or CONFIG_PATH).read_text(encoding="utf-8"),
                            object_pairs_hook=_unique_object)
        return config if isinstance(config, dict) else {"configuration_error": True}
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"configuration_error": True}


def unavailable(status="uncalibrated", reason="Kalibrasi belum diaktifkan atau belum tersedia.", calibration_id=None):
    labels = {"uncalibrated": "Belum dikalibrasi", "configuration_error": "Konfigurasi bermasalah",
              "invalid_data": "Data tidak valid", "insufficient_data": "Data belum cukup",
              "scored": "Skor tersedia"}
    return dict(status=status, status_label=labels[status], score=None, reason=reason,
                calibration_id=calibration_id, components=None,
                trend=dict(status="unavailable", score=None, n_sessions=0, required_sessions=7,
                           reason="Tren belum tersedia: " + reason),
                admin_summary=labels[status] + ". " + reason + " Bukan keputusan FIT/UNFIT.")


def _finite(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _protocol_canonical(value):
    """JSON has one number type; 1 and 1.0 agree, while true and 1 do not."""
    def normalize(item):
        if isinstance(item, dict):
            return {k: normalize(v) for k, v in item.items()}
        if isinstance(item, list):
            return [normalize(v) for v in item]
        if type(item) is float and math.isfinite(item) and item.is_integer():
            return int(item)
        return item
    return _canonical(normalize(value))


def _config_error(config):
    if not isinstance(config, dict) or config.get("enabled") is not True:
        return "enabled harus boolean true atau false."
    for key in ("calibration_id", "version", "calibration_ref", "protocol_ref"):
        if not isinstance(config.get(key), str) or not config[key].strip():
            return f"Metadata {key} belum tersedia."
    if not isinstance(config.get("protocol"), dict) or not config["protocol"]:
        return "Definisi protocol kalibrasi harus objek nonkosong."
    try:
        _canonical(config)
    except (ValueError, TypeError, OverflowError):
        return "Konfigurasi harus berupa JSON finite."
    for key in ("rt_fast_ms", "rt_slow_ms", "perclos_low_pct", "perclos_high_pct"):
        if not _finite(config.get(key)):
            return f"Batas {key} harus angka finite."
    if not 0 < config["rt_fast_ms"] < config["rt_slow_ms"]:
        return "Wajib 0 < rt_fast_ms < rt_slow_ms."
    if not 0 <= config["perclos_low_pct"] < config["perclos_high_pct"] <= 100:
        return "Wajib 0 <= perclos_low_pct < perclos_high_pct <= 100."
    if type(config.get("min_correct")) is not int or config["min_correct"] < 1:
        return "min_correct harus bilangan bulat positif."
    weights = config.get("weights")
    if (not isinstance(weights, dict) or set(weights) != {"accuracy", "reaction", "ocular"}
            or not all(_finite(v) and 0 <= v <= 1 for v in weights.values())
            or not math.isclose(sum(weights.values()), 1, rel_tol=0, abs_tol=1e-12)):
        return "Bobot tiga komponen harus finite, nonnegatif, dan berjumlah satu."
    return None


EXPERIMENT_CONFIG_PATH = Path(__file__).with_name('experimental_scoring_config.json')
EXPERIMENT_IDS = frozenset({'TEST-P01', 'TEST-P02', 'TEST-P03', 'TEST-P04', 'TEST-P05'})

# Kunci protokol yang hanya mendokumentasikan asal-usul sinyal, bukan definisi
# pengukuran. Disimpan di rekaman mode panel dan diabaikan saat mencocokkan
# protokol. Jangan tambah kunci di sini tanpa alasan yang setara.
PROVENANCE_KEYS = frozenset({'panel_timing'})


def evaluate(row, acquisition_valid, config):
    """Trial profiles use a separate approved experimental scale, never calibration."""
    if row.get('nim') not in EXPERIMENT_IDS:
        if isinstance(config, dict) and config.get('mode') == 'experimental':
            return unavailable('configuration_error', 'Parameter eksperimen hanya untuk lima ID profil uji yang ditetapkan.')
        return _evaluate(row, acquisition_valid, config)
    trial = load_config(EXPERIMENT_CONFIG_PATH)
    if trial is None or trial.get('enabled') is False:
        result = unavailable(reason='Parameter eksperimen belum tersedia atau dinonaktifkan.')
    elif trial.get('mode') != 'experimental':
        result = unavailable('configuration_error', 'Mode konfigurasi uji wajib experimental.')
    else:
        result = _evaluate(row, acquisition_valid, trial)
    result['mode'] = 'experimental'
    if result['status'] == 'scored':
        result['status_label'] = 'Skor eksperimen (belum tervalidasi)'
        result['reason'] = ('Poin gabungan dengan parameter uji yang disetujui, bukan kalibrasi empiris. '
                            'Tersedia sejak sesi pertama yang memenuhi syarat; tidak menunggu 7 sesi. '
                            'Proyeksi retrospektif: dihitung dengan parameter eksperimen saat dibaca.')
        result['admin_summary'] = result['status_label'] + '. ' + result['reason'] + ' Bukan keputusan FIT/UNFIT.'
    else:
        result['admin_summary'] = 'Mode eksperimen, belum tervalidasi. ' + result['admin_summary']
    result['trend']['reason'] = ('Profil uji tidak membentuk tren penelitian. '
                                'Jumlah tes menuju 7 kali dicatat terpisah pada progres peserta.')
    return result


def _evaluate(row, acquisition_valid, config):
    """Compute only after audited acquisition, explicit calibration and data checks.

    Python round implements the approved round formula (ties to even). No
    component is substituted and no weights are renormalized on missing data.
    """
    if config is None or (isinstance(config, dict) and config.get("enabled") is False):
        return unavailable()
    error = _config_error(config)
    if error:
        return unavailable("configuration_error", error)
    fingerprint = hashlib.sha256(_canonical(config).encode()).hexdigest()
    identity = f"{config['calibration_id']}@{config['version']}:sha256:{fingerprint}"
    if acquisition_valid is not True or row.get("valid") is not True:
        return unavailable("invalid_data", "Akuisisi gagal audit; lihat peringatan kualitas.", identity)
    try:
        # panel_timing adalah asal-usul sinkronisasi jam (bukan konstanta
        # pengukuran). Ia dicatat di setiap rekaman mode panel, jadi harus
        # diabaikan saat mencocokkan protokol - tetapi hanya kunci itu.
        # Kunci lain yang tidak dikenal tetap menggagalkan pencocokan supaya
        # perubahan protokol yang sebenarnya tidak lolos diam-diam.
        row_protocol = row.get("protocol")
        if isinstance(row_protocol, dict):
            row_protocol = {k: v for k, v in row_protocol.items() if k not in PROVENANCE_KEYS}
        protocol_matches = _protocol_canonical(row_protocol) == _protocol_canonical(config["protocol"])
    except (TypeError, ValueError, OverflowError):
        protocol_matches = False
    if not protocol_matches:
        return unavailable("invalid_data", "Protokol rekaman tidak tersedia atau tidak sesuai kalibrasi.", identity)
    for key in ("tes_a_n_total", "tes_a_n_correct", "tes_a_rt_correct_median_ms", "eye_perclos_pct"):
        value = row.get(key)
        if value is not None and (not _finite(value) or value < 0):
            return unavailable("invalid_data", f"Metrik {key} tidak valid.", identity)
    total, correct = row.get("tes_a_n_total"), row.get("tes_a_n_correct")
    if total is not None and (total <= 0 or total != int(total)):
        return unavailable("invalid_data", "n_total harus bilangan bulat positif.", identity)
    expected_trials = config['protocol'].get('n_trials')
    if type(expected_trials) in (int, float) and total is not None and total != expected_trials:
        return unavailable('invalid_data', 'Jumlah trial tidak sesuai protokol sesi lengkap.', identity)
    if correct is not None and (correct != int(correct) or (total is not None and correct > total)):
        return unavailable("invalid_data", "n_correct tidak konsisten dengan n_total.", identity)
    # Legacy rows can omit n_invalid only when the other counts account for
    # every trial. Do not infer unrecorded invalid/lapse/anticipatory counts.
    count_keys = ("tes_a_n_clean", "tes_a_n_error", "tes_a_n_lapse", "tes_a_n_anticipatory")
    if any(row.get(key) is None for key in count_keys):
        return unavailable("insufficient_data", "Jumlah kategori trial tidak lengkap.", identity)
    counts = [row[key] for key in count_keys]
    invalid = row.get("tes_a_n_invalid")
    if (any(not _finite(v) or v < 0 or v != int(v) for v in counts)
            or (invalid is not None and (not _finite(invalid) or invalid < 0 or invalid != int(invalid)))):
        return unavailable("invalid_data", "Jumlah kategori trial tidak valid.", identity)
    clean, errors, lapse, anticipatory = counts
    if invalid is not None and invalid > 0:
        return unavailable("invalid_data", "Ada trial rusak secara teknis; bukan penalti performa peserta.", identity)
    subtotal = clean + lapse + anticipatory
    if (total is not None and subtotal + (0 if invalid is None else invalid) != total
            or correct is not None and clean != correct + errors):
        return unavailable("invalid_data", "Jumlah kategori trial tidak konsisten atau tidak dapat diverifikasi.", identity)
    rt, perclos = row.get("tes_a_rt_correct_median_ms"), row.get("eye_perclos_pct")
    if (rt is not None and rt <= 0) or (perclos is not None and perclos > 100):
        return unavailable("invalid_data", "Rentang RT/PERCLOS tidak valid.", identity)
    if total is None or correct is None or correct < config["min_correct"] or rt is None or perclos is None:
        return unavailable("insufficient_data", "Metrik wajib hilang atau jawaban benar kurang dari min_correct kalibrasi; bobot tidak dialihkan.", identity)
    accuracy = row["tes_a_n_correct"] / row["tes_a_n_total"]
    reaction = (config["rt_slow_ms"] - row["tes_a_rt_correct_median_ms"]) / (config["rt_slow_ms"] - config["rt_fast_ms"])
    ocular = (config["perclos_high_pct"] - row["eye_perclos_pct"]) / (config["perclos_high_pct"] - config["perclos_low_pct"])
    components = dict(accuracy=accuracy, reaction=max(0., min(1., reaction)),
                      ocular=max(0., min(1., ocular)))
    reason = "Proyeksi retrospektif dengan kalibrasi saat ini; bukan snapshot saat akuisisi."
    result = unavailable("scored", reason, identity)
    result.update(score=round(1 + 99 * sum(config["weights"][k] * v for k, v in components.items())),
                  components=components)
    return result


def _timestamp(value):
    from datetime import datetime
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def trend_for(target, candidates):
    """Mean of last five eligible sessions including current, gated at seven.

    Current is counted once. Other equal-time sessions are excluded. Naive timestamps compare
    only to naive timestamps; never guess a timezone for historical records.
    Every score is a current-calibration projection, not a saved old snapshot.
    """
    result = dict(status="unavailable", score=None, n_sessions=0, required_sessions=7,
                  reason="Tren memerlukan skor saat ini, identitas, waktu, dan sesi non-pengembangan.")
    current = target.get("scoring") or {}
    cutoff = _timestamp(target.get("saved_at"))
    nim, sid = target.get("nim"), target.get("session_id")
    if (current.get("status") != "scored" or target.get("development") is not False
            or not _finite(current.get('score')) or not 1 <= current['score'] <= 100
            or target.get("valid") is not True or not isinstance(nim, str) or not nim.strip()
            or not isinstance(sid, str) or not sid.strip() or cutoff is None):
        return result
    eligible = []
    counts = {}
    for candidate in candidates:
        stamp = _timestamp(candidate.get("saved_at"))
        candidate_id = candidate.get("session_id")
        if (candidate.get("nim") != nim or not isinstance(candidate_id, str) or not candidate_id.strip()
                or candidate_id == sid or stamp is None
                or (stamp.tzinfo is None) != (cutoff.tzinfo is None) or stamp >= cutoff):
            continue
        # Duplicate identities are ambiguous even if only one copy passes audit.
        counts[candidate_id] = counts.get(candidate_id, 0) + 1
        value = candidate.get("scoring") or {}
        if (candidate.get("development") is not False or candidate.get("valid") is not True
                or value.get("status") != "scored" or not current.get("calibration_id")
                or value.get("calibration_id") != current["calibration_id"]
                or not _finite(value.get("score")) or not 1 <= value["score"] <= 100):
            continue
        eligible.append((stamp, candidate_id, value["score"]))
    eligible = sorted(item for item in eligible if counts[item[1]] == 1)
    eligible.append((cutoff, sid, current['score']))
    result.update(status="insufficient_data", n_sessions=len(eligible),
                  reason="Memerlukan 7 sesi unik yang memenuhi syarat, termasuk sesi ini: valid, non-pengembangan, NIM, protokol dan sidik kalibrasi sama.")
    if len(eligible) >= 7:
        result.update(status="ready", score=sum(item[2] for item in eligible[-5:]) / 5,
                      reason="Rerata 5 sesi terakhir termasuk sesi ini, dari sedikitnya 7 sesi yang memenuhi syarat; dihitung dengan kalibrasi saat ini. Bukan perbandingan terhadap baseline atau keputusan kesiapan.")
    return result
