"""
FIT-SCAN - kiosk.py: orkestrator satu sesi penuh
=================================================
Menjalankan server lokal yang melayani halaman sesi, lalu menggabungkan
dua kanal jadi SATU baris data.

    Kanal 1 (browser) : Tes A -> waktu reaksi presisi (rAF)
    Kanal 2 (python)  : segmen pasif -> PERCLOS, kedip, pose

KENAPA SERVER LOKAL, BUKAN VNC
    Browser harus jalan di MESIN YANG SAMA dengan Python. Kalau stimulus
    dirender di mesin lain lewat VNC, latensi tampilan masuk ke RT
    terukur dan menambah jitter ke IQR RT - metrik utama proyek.
    Di Pi, kiosk.py dan chromium jalan di Pi yang sama.

TANPA DEPENDENSI BARU
    Hanya stdlib (http.server). Tidak ada Flask/FastAPI. Yang sudah
    terpasang cuma mediapipe/opencv/numpy, dan itu tetap dipakai
    lewat capture.py.

ALUR
    operator:  python kiosk.py --nim 0000000
      -> server jalan, browser kebuka
      -> subjek: consent -> kondisi -> Tes A -> rileks 30 dtk
      -> browser POST hasil Tes A
      -> server: capture pasif 30 dtk -> analyze -> gabung -> simpan
      -> browser tampilkan "selesai"

CATATAN ETIS
    Modul ini TIDAK menulis absensi. Tidak ada tabel absensi, tidak ada
    status kelulusan praktik. Output murni baris data riset (D23/D42).
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sys
import threading
import time
import traceback
import webbrowser
from uuid import uuid4
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit, unquote, quote

import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyzer
import capture as capture_mod
import tes_a
import results_store
import participants
from pipeline import analyze_capture
from session_guard import SessionGuard, BUSY_ERROR

_SESSION_GUARD = SessionGuard()  # shared by all HTTP listeners in this process

STATIC = HERE / "static"
RUNS = HERE / "runs"
MAX_BODY = 8 * 1024 * 1024        # 8 MB - cukup untuk JSON trial
_SHOW_CAM = True                  # default: tampilkan jendela kamera saat segmen pasif


def new_session_id() -> str:
    """Unique before saving too; concurrent/unsaved sessions need no counter."""
    return f"S{time.strftime('%y%m%d')}-{uuid4().hex}"


def safe_name(s: str) -> str:
    """Bersihkan NIM sebelum dipakai di nama berkas (jangan percaya input)."""
    return re.sub(r"[^0-9A-Za-z._-]", "_", (s or "anon"))[:24] or "anon"


# ---------------------------------------------------------------------------
# orkestrasi satu sesi
# ---------------------------------------------------------------------------

def _validate_payload(payload: dict) -> float:
    if not isinstance(payload, dict) or payload.get("consent") is not True:
        raise ValueError("consent eksplisit diperlukan; data tidak disimpan")
    # Python's JSON parser accepts NaN/Infinity, but they are not valid JSON
    # and cannot be preserved as trustworthy raw measurements.
    json.dumps(payload, allow_nan=False)
    participants.resolve(payload)  # Reject unknown profiles before capture/write.
    seconds = float(payload.get("passive_s") or 30.0)
    if not results_store.finite(seconds) or seconds <= 0:
        raise ValueError("passive_s harus positif dan finite")
    return seconds


def run_session(payload: dict) -> dict:
    """
    Jalankan segmen pasif, analisis kedua kanal, gabungkan, simpan.

    Selalu mengembalikan dict; tidak pernah melempar keluar supaya
    browser tidak menerima error jaringan yang membingungkan subjek.
    """
    try:
        passive_s = _validate_payload(payload)
    except (ValueError, TypeError, OverflowError) as exc:
        return {"valid": False, "error": str(exc)}
    t0 = time.perf_counter()
    profile = participants.resolve(payload)
    nim = profile['participant_id'] if profile else str(payload.get("nim", ""))[:32]
    sid = str(payload.get("session_id") or new_session_id())
    trials_raw = payload.get("trials") or []


    # Data dari mode uji (autoplay/fast) TIDAK BOLEH masuk dataset riset.
    # Ditandai eksplisit di baris dan di nama sesi supaya tidak pernah
    # ikut terhitung waktu analisis.
    test_run = bool(payload.get("test_run")) or profile is not None
    if test_run:
        sid = f"TEST-{sid}"
        print("  !! MODE UJI (profil/autoplay/fast) - baris ini BUKAN data riset")

    row: dict = {
        "schema_version": 2,
        "trials": trials_raw,
        "test_run": test_run,
        "nim": nim,
        "participant_id": profile['participant_id'] if profile else None,
        "participant_name": profile['participant_name'] if profile else None,
        "session_id": sid,
        "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        # --- kondisi subjek (Kanal 0: self-report) ---
        "consent": bool(payload.get("consent")),
        "consent_ts": payload.get("consent_ts"),
        "kss": payload.get("kss"),
        "sleep_window": payload.get("sleep_window"),
        "sleep_duration": payload.get("sleep_duration"),
        "caffeine": payload.get("caffeine"),
        "clock_offset_ms": payload.get("clock_offset_ms"),
        "button_latency_ms": payload.get("button_latency_ms"),
        "protocol": payload.get("protocol") or tes_a.emit_config(),
        "valid": False,
        "error": None,
    }


    # --- KANAL 1: Tes A -----------------------------------------------------
    try:
        sess = tes_a.Session.from_dict({
            "nim": nim, "session_id": sid,
            "clock_offset_ms": payload.get("clock_offset_ms") or 0.0,
            "fps_mean": 30.0, "trials": trials_raw, "ocular": {},
        })
        c1 = tes_a.rt_stats(tes_a.clean(sess.trials))
        row["tes_a"] = c1
    except Exception as e:
        row["tes_a"] = {"valid": False, "reason": f"{type(e).__name__}: {e}"}

    # --- KANAL 2: segmen pasif ---------------------------------------------
    RUNS.mkdir(parents=True, exist_ok=True)
    out_prefix = str(RUNS / f"passive_{safe_name(sid)}_{safe_name(nim)}_{uuid4().hex}")
    show_cam = bool(payload.get("show_cam", _SHOW_CAM))
    try:
        meta = capture_mod.run_capture(passive_s, out_prefix,
                                       show=show_cam,
                                       progress=True,
                                       countdown=False,
                                       use_pool=True)
        gate = _gate(meta)
        row["passive_gate"] = gate
        row["passive"] = meta

        lms = np.load(f"{out_prefix}.npy")
        c2 = analyze_capture(lms, meta)
        row["ocular"] = c2
    except Exception as e:
        row["ocular"] = {"error": f"{type(e).__name__}: {e}"}
        row["passive_gate"] = {"verdict": "GAGAL", "issues": [str(e)]}
    finally:
        p = Path(f"{out_prefix}.npy")
        if p.exists():
            p.unlink()          # npy bisa besar; metriknya sudah tersimpan

    # --- gabung jadi satu baris rata (D49: shape sama dgn tes_a.to_row) -----
    row = _flatten(row, sid, nim)
    row["elapsed_s"] = round(time.perf_counter() - t0, 1)
    _write(row, sid, nim)
    return row


def _gate(meta: dict) -> dict:
    """Quality gate ringkas untuk segmen pasif (rujukan: D53)."""
    from pipeline import quality_gate
    return quality_gate(meta)


def _flatten(row: dict, sid: str, nim: str) -> dict:
    """Ratakan kedua kanal jadi satu dict - bentuk final untuk SQLite/CSV."""
    out = {
        "schema_version": row.get("schema_version", 2),
        "protocol": row.get("protocol"),
        "trials": row.get("trials", []),
        "error": row.get("error"),
        "development": results_store.development(row),
        "test_run": row.get("test_run", False),
        "participant_id": row.get("participant_id"),
        "participant_name": row.get("participant_name"),
        "nim": nim, "session_id": sid, "saved_at": row["saved_at"],
        "consent": row["consent"], "consent_ts": row["consent_ts"],
        "kss": row["kss"], "sleep_window": row["sleep_window"],
        "sleep_duration": row["sleep_duration"], "caffeine": row["caffeine"],
        "elapsed_s": row.get("elapsed_s"),
    }

    # Kanal 1
    t = row.get("tes_a") or {}
    for k in ("valid", "reason", "n_total", "n_clean", "n_anticipatory", "n_lapse",
              "n_error", "n_correct", "n_invalid", "rt_basis",
              "rt_correct_median_ms", "rt_correct_iqr_ms",
              "lapse_rate", "error_rate", "rt_median_ms",
              "rt_iqr_ms", "rt_sd_ms", "rt_mad_ms", "rt_min_ms", "rt_max_ms",
              "rt_drift_ms_per_trial", "rt_iqr_over_median"):
        if k in t:
            out[f"tes_a_{k}"] = t[k]

    # Kanal 2
    o = row.get("ocular") or {}
    for k in ("error", "perclos_pct", "perclos_flag", "perclos_from_blink_dur_pct",
              "blink_count", "blink_rate_per_min", "blink_dur_mean_ms",
              "closure_count", "closure_total_ms", "closure_longest_ms",
              "ear_median", "ear_median_over_open", "frac_below_close_thr",
              "pitch_std_deg", "pitch_median_deg", "ear_vs_pitch_r",
              "faceless_frames", "landmark_valid_frac", "window_valid_s",
              "fps_used", "time_basis", "timing_gap_count", "timing_gap_s", "diagnostic_flag", "signal_notes"):
        if k in o:
            out[f"eye_{k}"] = o[k]

    g = row.get("passive_gate") or {}
    out["eye_gate_verdict"] = g.get("verdict")
    out["eye_fps"] = g.get("fps")
    out["eye_fps_source"] = g.get("fps_source")
    out["eye_gate_issues"] = g.get("issues", [])

    # Validitas keseluruhan: butuh KEDUA kanal layak
    t_ok = bool(t.get("valid"))
    e_ok = (g.get("verdict") in ("BAIK", "CUKUP")
            and not o.get("error") and results_store.finite(o.get("perclos_pct"))
            and 0 <= o["perclos_pct"] <= 100)
    out["valid"] = bool(t_ok and e_ok)
    out["invalid_reason"] = None if out["valid"] else (
        "; ".join(filter(None, [
            None if t_ok else "tes A tidak cukup trial valid",
            None if e_ok else f"segmen pasif: {g.get('verdict')} / "
                              f"perclos {o.get('perclos_flag')}",
        ])))
    audited = results_store.public_result(out, "")
    if out["valid"] and not audited["valid"]:
        out["valid"] = False
        out["invalid_reason"] = "; ".join(audited["warnings"])
    return results_store.json_safe(out)


def _write(row: dict, sid: str, nim: str) -> str:
    RUNS.mkdir(parents=True, exist_ok=True)
    while True:
        name = f"session_{safe_name(sid)}_{safe_name(nim)}_{uuid4().hex}.json"
        p = RUNS / name
        try:
            fh = p.open("x", encoding="utf-8")
            break
        except FileExistsError:
            continue
    row["record_id"] = name
    with fh:
        json.dump(results_store.json_safe(row), fh, indent=2, default=float, allow_nan=False)
    return name


# ---------------------------------------------------------------------------
# server
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "FITSCAN/1.0"

    def log_message(self, fmt, *args):
        # ringkas; jangan banjiri konsol operator
        sys.stderr.write(f"  [{time.strftime('%H:%M:%S')}] {fmt % args}\n")

    # ---------------- util ----------------
    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        try:
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            # Response transport is not the operation lifetime. Work has already
            # finished; never retry a response on a disconnected browser socket.
            self.close_connection = True

    def _json(self, code: int, obj):
        self._send(code, json.dumps(results_store.json_safe(obj), default=float, allow_nan=False).encode("utf-8"))

    def _file(self, rel: str):
        try:
            root = STATIC.resolve()
            p = (root / rel).resolve()
            if "\x00" in rel or not p.is_relative_to(root) or not p.is_file():
                raise ValueError("not a static file")
            body = p.read_bytes()
            if rel == 'session.html' and getattr(self.server, 'rfid', None):
                body = body.replace(b'<body data-screen="id">', b'<body data-screen="id" data-reader="on">', 1)
        except (OSError, ValueError, RuntimeError):
            self._json(404, {"ok": False, "error": "tidak ditemukan"})
            return
        ctype, _ = mimetypes.guess_type(str(p))
        self._send(200, body, ctype or "application/octet-stream")

    # ---------------- GET ----------------
    def do_GET(self):
        parsed = urlsplit(self.path)
        path = unquote(parsed.path)
        if path in ("/", "/index.html", "/session", "/session.html"):
            self._file("session.html")
        elif path in ("/results", "/results.html"):
            self._file("results.html")
        elif path == "/api/results":
            self._json(200, results_store.list_results(RUNS))
        elif path == '/api/rfid' and getattr(self.server, 'rfid', None):
            self._json(200, self.server.rfid.snapshot())
        elif path == "/api/participants":
            self._json(200, participants.progress(RUNS))
        elif path == "/api/results/export.csv":
            records = results_store.list_results(RUNS)["results"]
            self._send(200, results_store.export_csv(records).encode("utf-8"), "text/csv; charset=utf-8")
        elif path == "/api/results/detail":
            records = parse_qs(parsed.query).get("record", [])
            try:
                if len(records) != 1:
                    raise ValueError("Tentukan satu nama rekaman.")
                self._json(200, {"result": results_store.read_record(RUNS, records[0])})
            except FileNotFoundError as exc:
                self._json(404, {"ok": False, "error": str(exc)})
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)})
        elif path == "/api/health":
            self._json(200, {
                "ok": True,
                "camera_ready": bool(capture_mod._CAM_POOL),
                "sessions": len(list(RUNS.glob("session_*.json"))),
            })
        elif path == "/api/warmup-camera":
            tokens = parse_qs(parsed.query, keep_blank_values=True).get("owner_token", [])
            token = tokens[0] if len(tokens) == 1 else (None if not tokens else "")
            guard = getattr(self.server, "session_guard", _SESSION_GUARD)
            if getattr(self.server, 'rfid', None) and not self.server.rfid.bound(token):
                self._json(409, {'ok': False, 'error': 'Konfirmasi identitas dahulu.'}); return
            worker = guard.begin(token)
            if worker is None:
                self._json(409, {"ok": False, "error": BUSY_ERROR})
                return
            def _warm():
                try:
                    capture_mod.get_camera()
                except Exception:
                    pass
                finally:
                    guard.finish(worker, release=False)
            try:
                threading.Thread(target=_warm, daemon=True).start()
            except Exception:
                guard.finish(worker)
                self._json(500, {"ok": False, "error": "Gagal memulai kamera."})
                return
            self._json(200, {"ok": True, "warming": True})
        elif path == "/api/new-session":
            self._json(200, {"session_id": new_session_id()})
        else:
            self._file(path.lstrip("/"))

    # ---------------- POST ----------------
    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            self._json(400, {"ok": False, "error": "body kosong atau terlalu besar"})
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception as e:
            self._json(400, {"ok": False, "error": f"JSON tidak valid: {e}"})
            return

        identity = getattr(self.server, 'rfid', None)
        if identity:
            if not isinstance(payload, dict):
                self._json(400, {'ok':False, 'error':'Data tidak valid.'}); return
            token, ticket = payload.get('owner_token'), payload.get('rfid_ticket')
            if path == '/api/rfid/cancel':
                ok = identity.cancel(ticket)
                self._json(200 if ok else 409, {'ok':ok}); return
            if path == '/api/session/claim':
                profile = identity.confirm(ticket, token)
                self._json(200 if profile else 409, {'ok':True,'profile':profile} if profile else
                           {'ok':False,'error':'Nama atau kartu tidak lagi menunggu konfirmasi. Tempelkan kartu kembali.'}); return
            if path == '/api/session/complete':
                profile = identity.bound(token)
                if not profile or any(payload.get(k) != profile['participant_id'] for k in ('nim','participant_id')):
                    self._json(409, {'ok':False, 'error':'Identitas tidak sama dengan kartu yang dikonfirmasi.'}); return
        if path in ("/api/session/claim", "/api/session/heartbeat", "/api/session/release"):
            token = payload.get("owner_token") if isinstance(payload, dict) else None
            operation = getattr(getattr(self.server, "session_guard", _SESSION_GUARD), path.rsplit("/", 1)[1])
            ok = operation(token)
            self._json(200 if ok else 409, {"ok": True} if ok else {"ok": False, "error": BUSY_ERROR})
        elif path == "/api/session/complete":
            try:
                _validate_payload(payload)
            except (ValueError, TypeError, OverflowError) as exc:
                self._json(400, {"ok": False, "error": results_store.public_warning(str(exc))})
                return
            guard = getattr(self.server, "session_guard", _SESSION_GUARD)
            worker = guard.begin(payload.get("owner_token"))
            if worker is None:
                self._json(409, {"ok": False, "error": BUSY_ERROR})
                return
            try:
                try:
                    print(f"\n  --- sesi diterima: nim={payload.get('nim')} "
                          f"trial={len(payload.get('trials') or [])} "
                          f"pasif={payload.get('passive_s')}s ---")
                    row = getattr(self.server, 'capture_session', run_session)(payload)
                finally:
                    guard.finish(worker)
                summary = {
                    "n_clean": row.get("tes_a_n_clean"),
                    "rt_iqr_ms": row.get("tes_a_rt_iqr_ms"),
                    "perclos_pct": row.get("eye_perclos_pct"),
                    "blink_rate_per_min": row.get("eye_blink_rate_per_min"),
                }
                print(f"  --- selesai: valid={row.get('valid')} "
                      f"({row.get('elapsed_s')}s) ---\n")
                self._json(200, {
                    "ok": bool(row.get("valid")),
                    "session_id": row.get("session_id"),
                    "summary": summary,
                    "message": row.get("invalid_reason"),
                    "result": results_store.read_record(RUNS, row["record_id"]),
                    "result_url": "/results?record=" + quote(row["record_id"], safe=""),
                })
            except Exception as e:
                traceback.print_exc()
                self._json(500, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        else:
            self._json(404, {"ok": False, "error": "endpoint tidak dikenal"})


# ---------------------------------------------------------------------------


def make_server(host: str, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), Handler)
    server.session_guard = _SESSION_GUARD
    return server


def main() -> int:
    global _SHOW_CAM
    ap = argparse.ArgumentParser(description="Kiosk FIT-SCAN (server sesi)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--nim", default="", help="pra-isi NIM (opsional)")
    ap.add_argument("--session", default="", help="ID sesi tetap (opsional)")
    ap.add_argument("--open", action="store_true", help="buka browser otomatis")
    ap.add_argument("--no-show", action="store_true",
                    help="jangan tampilkan jendela kamera saat segmen pasif")
    ap.add_argument("--no-warmup", action="store_true",
                    help="jangan panaskan kamera di background saat start")
    ap.add_argument("--serve-only", action="store_true",
                    help="jangan buka browser (untuk diuji lewat curl)")
    ap.add_argument('--rfid', action='store_true', help='Pakai reader USB FIT-SCAN untuk identitas peserta')
    a = ap.parse_args()
    if a.rfid and a.host != '127.0.0.1':
        ap.error('Mode RFID hanya tersedia pada 127.0.0.1.')
    if a.no_show:
        _SHOW_CAM = False

    srv = make_server(a.host, a.port)
    reader_proc = None
    if a.rfid:
        from rfid_identity import Identity, registry
        srv.rfid = Identity(registry(HERE), srv.session_guard)
        reader_proc = srv.rfid.listen()
    qs = []
    if a.nim:
        qs.append(f"nim={a.nim}")
    if a.session:
        qs.append(f"session={a.session}")
    url = f"http://{a.host}:{a.port}/" + (("?" + "&".join(qs)) if qs else "")

    print("=" * 66)
    print("FIT-SCAN kiosk")
    print("=" * 66)
    print(f"  URL      : {url}")
    print(f"  hasil    : {RUNS}")
    print(f"  kamera   : {'tampil saat rileks' if _SHOW_CAM else 'headless (--no-show)'}")
    print(f"  berhenti : Ctrl+C")
    print("=" * 66)

    if not a.no_warmup and not a.rfid:
        def _bg_warm():
            try:
                t0 = time.perf_counter()
                capture_mod.get_camera()
                print(f"  [WARMUP] kamera siap dalam {time.perf_counter()-t0:.2f}s (0.0s saat rileks nanti)")
            except Exception as e:
                print(f"  [WARMUP] gagal memanaskan kamera: {e}")
        threading.Thread(target=_bg_warm, daemon=True).start()

    if not a.serve_only:
        threading.Thread(target=lambda: (time.sleep(0.6), webbrowser.open(url)),
                         daemon=True).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  dihentikan.")
    finally:
        capture_mod.release_camera_pool()
        if reader_proc and reader_proc.poll() is None:
            reader_proc.terminate(); reader_proc.wait(timeout=5)
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
