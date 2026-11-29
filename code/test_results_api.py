"""Offline results/audit regression tests; capture is never activated."""
import unittest
import tes_a


def trials():
    return [dict(index=i, onset_ms=i * 2000, resp_ms=i * 2000 + rt,
                 stim_color="MERAH", resp_color=color, stim_position="ATAS")
            for i, (rt, color) in enumerate([(200, "MERAH"), (300, "MERAH"),
                                             (400, "MERAH"), (900, "BIRU")])]


class ReactionTests(unittest.TestCase):
    def test_correct_only_is_additive_not_redefinition(self):
        stats = tes_a.rt_stats(tes_a.clean(tes_a.Session.from_dict({"trials": trials()}).trials))
        self.assertEqual(stats["rt_median_ms"], 350)
        self.assertEqual(stats["n_clean"], 4)
        self.assertEqual(stats.get("n_correct"), 3)
        self.assertEqual(stats.get("n_invalid"), 0)
        self.assertEqual(stats.get("rt_correct_median_ms"), 300)
        self.assertEqual(stats.get("rt_correct_iqr_ms"), 100)
        self.assertEqual(stats.get("rt_basis"), "all_nonanticipatory_responses_including_errors")

    def test_invalid_times_colors_and_stale_derived_values(self):
        bad = []
        for changes in ({"onset_ms": float("nan")}, {"resp_ms": float("inf")},
                        {"resp_ms": "300"}, {"stim_color": "PURPLE"},
                        {"resp_color": "PURPLE"}, {"onset_ms": None},
                        {"onset_ms": True}, {"index": float("nan")}):
            bad.append(dict(trials()[0], **changes))
        stats = tes_a.rt_stats(tes_a.clean(tes_a.Session.from_dict({"trials": bad}).trials))
        self.assertEqual(stats["n_clean"], 0)
        self.assertEqual(stats["n_invalid"], len(bad))
        self.assertFalse(stats["valid"])
        trial = tes_a.Trial(**trials()[0]).compute()
        trial.resp_ms = None
        trial.compute()
        trial.resp_ms = 200
        self.assertFalse(trial.compute().lapse)
        lapse = tes_a.Trial(index=0, onset_ms=0, stim_color="MERAH").compute()
        self.assertEqual(tes_a.clean([lapse])["n_lapse"], 1)


def saved_row():
    return dict(schema_version=2, nim="123", session_id="S1", saved_at="2026-10-18T12:00:00",
                test_run=False, valid=True, tes_a_valid=True, tes_a_n_total=4,
                tes_a_n_clean=4, tes_a_n_correct=3, tes_a_n_error=1,
                tes_a_n_lapse=0, tes_a_n_anticipatory=0, tes_a_n_invalid=0,
                tes_a_rt_median_ms=350, tes_a_rt_iqr_ms=250,
                tes_a_rt_correct_median_ms=300, tes_a_rt_correct_iqr_ms=100,
                tes_a_rt_basis="all_nonanticipatory_responses_including_errors",
                eye_perclos_pct=2, eye_blink_count=4, eye_blink_rate_per_min=8,
                eye_closure_count=0, eye_fps=30, eye_landmark_valid_frac=0.99,
                eye_gate_verdict="BAIK", elapsed_s=30)


class AuditTests(unittest.TestCase):
    def test_public_projection_and_legacy_audit_without_mutation(self):
        import importlib.util
        self.assertIsNotNone(importlib.util.find_spec("results_store"), "results_store belum ada")
        import results_store
        import copy
        row = saved_row()
        row.pop("schema_version")
        row.pop("tes_a_rt_correct_median_ms")
        row.pop("tes_a_rt_correct_iqr_ms")
        row.pop("tes_a_n_correct")
        row["nim"] = "TEST-manual"
        before = copy.deepcopy(row)
        result = results_store.public_result(row, "session_legacy.json")
        self.assertEqual(row, before)
        self.assertEqual(set(result), {"record_id", "session_id", "nim", "saved_at", "development",
                                      "legacy", "valid", "quality_label", "warnings", "metrics", "scoring",
                                      "participant_id", "participant_name"})
        self.assertEqual(set(result["metrics"]), {"n_total", "n_clean", "n_correct", "n_error", "n_lapse",
                          "n_anticipatory", "rt_median_ms", "rt_iqr_ms", "rt_correct_median_ms",
                          "rt_correct_iqr_ms", "perclos_pct", "blink_count", "blink_rate_per_min",
                          "closure_count", "fps", "landmark_valid_frac", "elapsed_s"})
        self.assertTrue(result["development"])
        self.assertTrue(result["legacy"])
        self.assertIsNone(result["metrics"]["rt_correct_median_ms"])
        self.assertIsNone(result["metrics"]["n_correct"])
        text = " ".join(result["warnings"])
        for term in ("n_clean", "correct-only", "test_run"):
            self.assertIn(term, text)
        self.assertIn("akuisisi", result["quality_label"].lower())

    def test_audit_rejects_critical_values_and_preserves_signal_warnings(self):
        import results_store
        import json
        for key, value in (("eye_perclos_pct", float("nan")), ("eye_fps", None),
                           ("tes_a_rt_median_ms", float("inf")), ("tes_a_n_clean", 99),
                           ("tes_a_n_error", -1), ("tes_a_n_correct", 2),
                           ("eye_perclos_pct", 101), ("eye_error", "camera unavailable"),
                           ("eye_gate_verdict", "GAGAL"), ("eye_landmark_valid_frac", 0.1)):
            with self.subTest(key=key, value=value):
                result = results_store.public_result(dict(saved_row(), **{key: value}), "session_bad.json")
                self.assertFalse(result["valid"])
                self.assertGreater(len(result["warnings"]), 1)
                json.dumps(result, allow_nan=False)
        row = dict(saved_row(), eye_signal_notes=["verifikasi pose"],
                   eye_diagnostic_flag="perlu_verifikasi_pose", eye_gate_issues=["fps rendah"])
        result = results_store.public_result(row, "session_signal.json")
        self.assertTrue(result["valid"])
        self.assertIn("verifikasi pose", " ".join(result["warnings"]))
        self.assertIn("fps rendah", " ".join(result["warnings"]))
        self.assertIn("catatan", result["quality_label"].lower())
        empty = results_store.public_result({}, "session_empty.json")
        self.assertFalse(empty["valid"])
        self.assertTrue(all(v is None for v in empty["metrics"].values()))


    def test_legacy_error_count_and_nonfinite_optional_metrics_are_audited(self):
        import results_store
        for changes in ({"tes_a_n_correct": None, "tes_a_n_error": 5},
                        {"tes_a_n_correct": None, "tes_a_n_error": 2, "tes_a_n_clean": 1},
                        {"tes_a_rt_correct_iqr_ms": float("nan")},
                        {"eye_blink_count": float("inf")}):
            result = results_store.public_result(dict(saved_row(), **changes), "session_bad.json")
            self.assertFalse(result["valid"], changes)
        row = dict(saved_row(), eye_error="FileNotFoundError: 'C:\\private\\subject\\file.npy'",
                   eye_gate_issues=["cannot open /home/private/file.npy"],
                   eye_signal_notes=["unable to read 'D:/Private Folder/file.npy'"])
        warnings = " ".join(results_store.public_result(row, "session_bad.json")["warnings"])
        self.assertIn("FileNotFoundError", warnings)
        for path in ("C:\\private", "/home/private", "D:/Private Folder"):
            self.assertNotIn(path, warnings)
        self.assertIn("C:\\private", row["eye_error"])


class HTTPTests(unittest.TestCase):
    def setUp(self):
        import json
        import tempfile
        import threading
        from pathlib import Path
        from unittest.mock import patch
        import kiosk
        self.kiosk = kiosk
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runs = self.root / "runs"
        self.static = self.root / "static"
        self.runs.mkdir()
        self.static.mkdir()
        (self.static / "results.html").write_text("<h1>Results fixture</h1>", encoding="utf-8")
        for name, row in (("session_old.json", dict(saved_row(), saved_at="2026-01-01")),
                          ("session_new.json", dict(saved_row(), nim="=2+2")),
                          ("session_null.json", None), ("passive_private.json", {"secret": 1})):
            (self.runs / name).write_text(json.dumps(row), encoding="utf-8")
        (self.runs / "session_broken.json").write_text("{broken", encoding="utf-8")
        self.originals = {p.name: p.read_bytes() for p in self.runs.iterdir()}
        for name, value in (("RUNS", self.runs), ("STATIC", self.static)):
            p = patch.object(kiosk, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(kiosk.capture_mod, "run_capture", side_effect=AssertionError("real camera forbidden"))
        self.capture = p.start()
        self.addCleanup(p.stop)
        p = patch.object(kiosk.capture_mod, "get_camera", side_effect=AssertionError("real camera forbidden"))
        p.start()
        self.addCleanup(p.stop)
        self.server = kiosk.make_server("127.0.0.1", 0)
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 2)
        self.addCleanup(self.server.shutdown)

    def request(self, path, payload=None):
        import http.client
        import json
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        try:
            conn.request("GET" if payload is None else "POST", path,
                         body=None if payload is None else json.dumps(payload),
                         headers={} if payload is None else {"Content-Type": "application/json"})
            response = conn.getresponse()
            body = response.read().decode("utf-8")
            return response.status, body, response.getheader("Content-Type")
        finally:
            conn.close()

    def test_list_detail_scan_errors_no_mutation(self):
        import json
        status, text, _ = self.request("/api/results")
        self.assertEqual(status, 200)
        data = json.loads(text)
        self.assertEqual(data["total"], len(data["results"]))
        self.assertEqual([r["record_id"] for r in data["results"]], ["session_new.json", "session_old.json"])
        self.assertEqual({e["record_id"] for e in data["errors"]}, {"session_null.json", "session_broken.json"})
        self.assertNotIn(str(self.root), text)
        status, text, _ = self.request("/api/results/detail?record=session_new.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text)["result"], data["results"][0])
        self.assertEqual(self.originals, {p.name: p.read_bytes() for p in self.runs.iterdir()})
        self.capture.assert_not_called()

    def test_csv_matches_projection_and_blocks_formulas(self):
        import csv
        import io
        import json
        status, body, ctype = self.request("/api/results/export.csv")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", ctype)
        exported = list(csv.DictReader(io.StringIO(body)))
        listed = json.loads(self.request("/api/results")[1])["results"]
        self.assertEqual(len(exported), len(listed))
        self.assertEqual(exported[0]["nim"], "'=2+2")
        for actual, result in zip(exported, listed):
            self.assertEqual(set(actual), (set(result) - {"metrics", "scoring"}) | set(result["metrics"]) |
                             {"score", "scoring_mode", "scoring_status", "scoring_status_label", "scoring_reason", "calibration_id",
                              "trend_score", "trend_status", "trend_n_sessions", "trend_required_sessions", "trend_reason"})
            self.assertEqual(actual["score"], "")
            self.assertEqual(actual["scoring_status"], "uncalibrated")
            self.assertEqual(actual["trend_score"], "")
            for key, value in result["metrics"].items():
                self.assertEqual(actual[key], "" if value is None else str(value))
        import results_store
        for value in ("=SUM(A1)", "+cmd", "-cmd", "@formula", "\t=cmd", "\n+cmd", "  =cmd"):
            public = dict(listed[0], nim=value)
            cell = list(csv.DictReader(io.StringIO(results_store.export_csv([public]))))[0]["nim"]
            self.assertTrue(cell.startswith("'"), cell)

    def test_results_page_and_static_true_containment(self):
        sibling = self.root / "static_private"
        sibling.mkdir()
        (sibling / "secret.txt").write_text("SECRET", encoding="utf-8")
        # startswith(STATIC) used to accept this sibling directory.
        self.assertEqual(self.request("/../static_private/secret.txt")[0], 404)
        for path in ("/%2e%2e/static_private/secret.txt", "/..%5cstatic_private%5csecret.txt",
                     "/../runs/session_old.json", "/runs/session_old.json", "/%00"):
            with self.subTest(path=path):
                status, body, _ = self.request(path)
                self.assertEqual(status, 404)
                self.assertNotIn("SECRET", body)
        status, body, _ = self.request("/results?record=session_old.json")
        self.assertEqual(status, 200)
        self.assertIn("Results fixture", body)
        for record in ("../session_old.json", "..%5csession_old.json", "C:%5csecret.json",
                       "session_old.json%00", "passive_private.json", "session_old.json:stream"):
            status, body, _ = self.request("/api/results/detail?record=" + record)
            self.assertEqual(status, 400)
            self.assertNotIn(str(self.root), body)
        self.assertEqual(self.request("/api/results/detail?record=session_missing.json")[0], 404)
        self.assertEqual(self.request("/api/results/detail?record=session_null.json")[0], 400)
        self.assertEqual(self.request("/api/results/detail")[0], 400)

    def test_consent_rejection_never_writes_or_captures(self):
        import json
        for consent in (None, False, "false", 1):
            payload = {"trials": trials(), "consent": consent, "nim": "TEST-no-consent"}
            status, body, _ = self.request("/api/session/complete", payload)
            self.assertEqual(status, 400)
            self.assertFalse(json.loads(body)["ok"])
            self.assertEqual(self.originals, {p.name: p.read_bytes() for p in self.runs.iterdir()})
            self.capture.assert_not_called()
        row = self.kiosk.run_session({"nim": "TEST-direct"})
        self.assertFalse(row["valid"])
        self.assertEqual(self.originals, {p.name: p.read_bytes() for p in self.runs.iterdir()})

    def test_complete_preserves_raw_and_unique_safe_records(self):
        import json
        from pathlib import Path
        from unittest.mock import patch
        import numpy as np
        prefixes = []
        def stub_capture(seconds, prefix, **kwargs):
            self.assertEqual(Path(prefix).parent, self.runs)
            prefixes.append(prefix)
            np.save(prefix + ".npy", np.zeros((1, 1)))
            return dict(fps_measured=30, landmark_valid_frac=0.99)
        self.capture.side_effect = stub_capture
        ocular = dict(perclos_pct=2, blink_count=4, blink_rate_per_min=8, closure_count=0,
                      landmark_valid_frac=0.99, signal_notes=["verifikasi pose"], fps_used=30)
        payload = dict(consent=True, nim="TEST-manual", session_id="../../S:1", trials=trials(),
                       protocol={"n_trials": 4, "label": "fixture"}, passive_s=0.01, test_run=False)
        ids = []
        with patch.object(self.kiosk.analyzer, "analyze", return_value=ocular):
            for _ in range(2):
                status, body, _ = self.request("/api/session/complete", payload)
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertIn("result", data)
                self.assertTrue(data["ok"])
                self.assertEqual(set(data), {"ok", "session_id", "summary", "message", "result", "result_url"})
                result = data["result"]
                self.assertTrue(result["development"])
                self.assertEqual(result["scoring"]["status"], "uncalibrated")
                self.assertIsNone(result["scoring"]["score"])
                self.assertFalse(result["legacy"])
                self.assertEqual(result["metrics"]["rt_correct_median_ms"], 300)
                record = result["record_id"]
                self.assertEqual(Path(record).name, record)
                ids.append(record)
                stored = json.loads((self.runs / record).read_text(encoding="utf-8"))
                self.assertEqual(stored["schema_version"], 2)
                self.assertEqual(stored["trials"], payload["trials"])
                self.assertEqual(stored["protocol"], payload["protocol"])
                self.assertFalse(stored["test_run"])
                self.assertTrue(stored["development"])
                self.assertIn("verifikasi pose", " ".join(result["warnings"]))
                self.assertTrue(data["result_url"].startswith("/results?record="))
                detail = json.loads(self.request("/api/results/detail?record=" + record)[1])["result"]
                self.assertEqual(detail, result)
                self.assertFalse(Path(prefixes[-1] + ".npy").exists())
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(len(set(prefixes)), 2)
        for name, content in self.originals.items():
            self.assertEqual((self.runs / name).read_bytes(), content)

    def test_enabled_complete_matches_list_detail_csv_with_ready_trend(self):
        import json
        import csv
        import io
        from unittest.mock import patch
        import numpy as np
        import scoring
        from test_scoring import calibration, row
        for i in range(6):  # current submission is the seventh eligible session
            previous = row(session_id=f"PRIOR{i}", saved_at=f"2000-01-{i + 1:02d}T12:00:00")
            (self.runs / f"session_prior{i}.json").write_text(json.dumps(previous), encoding="utf-8")
        def stub_capture(seconds, prefix, **kwargs):
            np.save(prefix + ".npy", np.zeros((1, 1)))
            return dict(fps_measured=30, landmark_valid_frac=0.99)
        self.capture.side_effect = stub_capture
        ocular = dict(perclos_pct=2, blink_count=4, blink_rate_per_min=8, closure_count=0,
                      landmark_valid_frac=0.99, signal_notes=["verifikasi pose"], fps_used=30)
        payload = dict(consent=True, nim="123", session_id="CURRENT", trials=trials(),
                       protocol=calibration()["protocol"], passive_s=.01, test_run=False)
        with patch.object(scoring, "load_config", return_value=calibration()), patch.object(self.kiosk.analyzer, "analyze", return_value=ocular):
            status, body, _ = self.request("/api/session/complete", payload)
            self.assertEqual(status, 200)
            result = json.loads(body)["result"]
            self.assertEqual(result["scoring"]["status"], "scored")
            self.assertEqual(result["scoring"]["trend"]["status"], "ready")
            self.assertEqual(result["scoring"]["trend"]["n_sessions"], 7)
            record = result["record_id"]
            self.assertEqual(result, json.loads(self.request("/api/results/detail?record=" + record)[1])["result"])
            listed = json.loads(self.request("/api/results")[1])["results"]
            self.assertEqual(result, next(r for r in listed if r["record_id"] == record))
            exported = list(csv.DictReader(io.StringIO(self.request("/api/results/export.csv")[1])))
            csv_row = next(r for r in exported if r["record_id"] == record)
            self.assertEqual(csv_row["score"], str(result["scoring"]["score"]))
            self.assertEqual(csv_row["trend_score"], str(result["scoring"]["trend"]["score"]))
            self.assertEqual(csv_row["scoring_status"], "scored")
        stored = json.loads((self.runs / record).read_text(encoding="utf-8"))
        self.assertNotIn("scoring", stored)  # projections, never snapshots
        for name, content in self.originals.items():
            self.assertEqual((self.runs / name).read_bytes(), content)

    def test_capture_errors_survive_flatten_and_nonfinite_never_passes(self):
        import json
        from unittest.mock import patch
        import numpy as np
        self.capture.side_effect = RuntimeError("camera stub unavailable")
        payload = dict(consent=True, nim="TEST-errors", session_id="TEST-errors", trials=trials())
        status, body, _ = self.request("/api/session/complete", payload)
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertFalse(data["ok"])
        record = data["result"]["record_id"]
        stored = json.loads((self.runs / record).read_text(encoding="utf-8"))
        self.assertEqual(stored.get("eye_error"), "RuntimeError: camera stub unavailable")
        self.assertIn("camera stub unavailable", " ".join(data["result"]["warnings"]))
        self.assertEqual(stored["protocol"], tes_a.emit_config())
        def stub(seconds, prefix, **kwargs):
            np.save(prefix + ".npy", np.zeros((1, 1)))
            return dict(fps_measured=30, landmark_valid_frac=0.99)
        self.capture.side_effect = stub
        with patch.object(self.kiosk.analyzer, "analyze", return_value={"perclos_pct": float("nan"), "landmark_valid_frac": 0.99}):
            status, body, _ = self.request("/api/session/complete", payload)
        self.assertEqual(status, 200)
        self.assertNotIn("NaN", body)
        data = json.loads(body)
        self.assertFalse(data["ok"])
        self.assertFalse(data["result"]["valid"])
        stored_text = (self.runs / data["result"]["record_id"]).read_text(encoding="utf-8")
        self.assertNotIn("NaN", stored_text)
        self.assertIsNone(json.loads(stored_text)["eye_perclos_pct"])
        payload["trials"] = [{"unexpected": 1}]
        self.capture.side_effect = RuntimeError("capture failed")
        data = json.loads(self.request("/api/session/complete", payload)[1])
        stored = json.loads((self.runs / data["result"]["record_id"]).read_text(encoding="utf-8"))
        self.assertIn("TypeError", stored["tes_a_reason"])
        self.assertEqual(stored["trials"], payload["trials"])

    def test_invalid_payloads_fail_before_capture_or_write(self):
        for extra in ({"passive_s": float("inf")}, {"passive_s": float("nan")},
                      {"passive_s": -1}, {"passive_s": "bad"},
                      {"trials": [dict(trials()[0], resp_ms=float("nan"))]}):
            with self.subTest(extra=extra):
                payload = dict(consent=True, nim="TEST-invalid", trials=trials(), **extra) if "trials" not in extra else dict(consent=True, nim="TEST-invalid", **extra)
                status, _, _ = self.request("/api/session/complete", payload)
                self.assertEqual(status, 400)
                self.capture.assert_not_called()
                self.assertEqual(self.originals, {p.name: p.read_bytes() for p in self.runs.iterdir()})
        self.assertEqual(self.request("/api/session/complete", [1, 2])[0], 400)


if __name__ == "__main__":
    unittest.main()
