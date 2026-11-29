"""Offline synthetic scoring fixtures; anchors below are NOT production calibration."""
import copy
import importlib.util
import json
import unittest
from pathlib import Path

from test_results_api import saved_row


def calibration():
    return dict(enabled=True, calibration_id="synthetic-only", version="fixture-v1",
                calibration_ref="synthetic test, not empirical validation", protocol_ref="fixture-protocol",
                protocol={"label": "synthetic"}, rt_fast_ms=200, rt_slow_ms=800,
                perclos_low_pct=0, perclos_high_pct=20, min_correct=1,
                weights={"accuracy": 1 / 3, "reaction": 1 / 3, "ocular": 1 / 3})


def row(**changes):
    return dict(saved_row(), protocol={"label": "synthetic"}, **changes)


class ScoringTests(unittest.TestCase):
    def test_default_fails_closed_with_stable_contract(self):
        self.assertIsNotNone(importlib.util.find_spec("scoring"), "scoring module required")
        import scoring
        config = scoring.load_config()
        self.assertIs(config["enabled"], False)
        for key in ("rt_fast_ms", "rt_slow_ms", "perclos_low_pct", "perclos_high_pct", "min_correct"):
            self.assertIsNone(config[key])
        import results_store
        for source in (row(), {}, dict(row(), schema_version=1)):
            result = results_store.public_result(source, "session_fixture.json")["scoring"]
            self.assertEqual(set(result), {"status", "status_label", "score", "reason", "calibration_id",
                                           "components", "trend", "admin_summary"})
            self.assertEqual(result["status"], "uncalibrated")
            self.assertIsNone(result["score"])
            self.assertIsNone(result["components"])
            self.assertIsNone(result["trend"]["score"])
            self.assertEqual(result["trend"]["required_sessions"], 7)
            json.dumps(result, allow_nan=False)

    def project(self, source=None, config=None):
        import results_store
        return results_store.public_result(source or row(), "session_fixture.json",
                                           config=calibration() if config is None else config)["scoring"]

    def test_formula_endpoints_and_monotonicity(self):
        c = calibration()
        source = row(tes_a_n_total=1000, tes_a_n_clean=1000, tes_a_n_correct=1000,
                     tes_a_n_error=0, tes_a_rt_correct_median_ms=200, eye_perclos_pct=0)
        self.assertEqual(self.project(source)["score"], 100)
        source.update(tes_a_n_correct=1, tes_a_n_error=999,
                      tes_a_rt_correct_median_ms=800, eye_perclos_pct=20)
        self.assertEqual(self.project(source)["score"], 1)
        value = self.project()
        self.assertEqual(value["status"], "scored")
        self.assertEqual(value["components"], {"accuracy": .75, "reaction": 5 / 6, "ocular": .9})
        self.assertEqual(value["score"], round(1 + 99 * (.75 + 5 / 6 + .9) / 3))
        self.assertTrue(value["calibration_id"].startswith("synthetic-only@fixture-v1:sha256:"))
        self.assertIn("retrospektif", value["reason"])
        for field, values in (("tes_a_rt_correct_median_ms", [100, 200, 300, 800, 900]),
                              ("eye_perclos_pct", [0, 2, 10, 20, 100])):
            scores = [self.project(row(**{field: v}))["score"] for v in values]
            self.assertEqual(scores, sorted(scores, reverse=True))
        scores = [self.project(row(tes_a_n_correct=n, tes_a_n_error=4 - n))["score"] for n in (1, 2, 3, 4)]
        self.assertEqual(scores, sorted(scores))
        # Explicit weights are used as-is, never silently rebalanced.
        c["weights"] = {"accuracy": .5, "reaction": .25, "ocular": .25}
        self.assertEqual(self.project(config=c)["score"], round(1 + 99 * (.5 * .75 + .25 * 5 / 6 + .25 * .9)))

    def test_seventh_session_unlocks_trend_including_current(self):
        import results_store, scoring
        c=calibration()
        target=results_store.public_result(row(session_id='CURRENT',saved_at='2026-10-20T12:00:00',eye_perclos_pct=18),'session_current.json',config=c)
        prior=[results_store.public_result(row(session_id=f'BEFORE{i}',saved_at=f'2026-10-{i+1:02d}T12:00:00',eye_perclos_pct=i),'session_'+str(i)+'.json',config=c) for i in range(6)]
        trend=scoring.trend_for(target,prior+[target])
        self.assertEqual(trend['status'],'ready')
        self.assertEqual(trend['n_sessions'],7)
        self.assertEqual(trend['score'],sum(p['scoring']['score'] for p in prior[-4:]+[target])/5)
        self.assertEqual(scoring.trend_for(target,prior[:5])['status'],'insufficient_data')

    def test_invalid_trial_never_becomes_performance_penalty(self):
        source=row(tes_a_n_total=5,tes_a_n_invalid=1)
        self.assertEqual(self.project(source)['status'],'invalid_data')
        self.assertIsNone(self.project(source)['score'])

    def test_malformed_configuration_never_scores(self):
        import scoring
        configs = [[], "bad", 1, True, {}, {"enabled": "true"}]
        for key, value in (("version", ""), ("calibration_id", None), ("calibration_ref", None),
                           ("protocol_ref", ""), ("protocol", {}), ("enabled", 1),
                           ("rt_fast_ms", None), ("rt_fast_ms", 800), ("rt_fast_ms", 0),
                           ("rt_slow_ms", float("inf")), ("rt_slow_ms", "800"),
                           ("perclos_low_pct", -1), ("perclos_high_pct", 101),
                           ("perclos_high_pct", 0), ("min_correct", 0), ("min_correct", True),
                           ("min_correct", 1.5), ("weights", None),
                           ("weights", {"accuracy": .2, "reaction": .2, "ocular": .2}),
                           ("weights", {"accuracy": 1, "reaction": -1, "ocular": 1}),
                           ("weights", {"accuracy": True, "reaction": 0, "ocular": 0})):
            configs.append(dict(calibration(), **{key: value}))
        for config in configs:
            with self.subTest(config=config):
                result = scoring.evaluate(row(), True, config)
                self.assertEqual(result["status"], "configuration_error")
                self.assertIsNone(result["score"])
                json.dumps(result, allow_nan=False)
        self.assertEqual(scoring.evaluate(row(), True, None)["status"], "uncalibrated")
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            self.assertIsNone(scoring.load_config(path))
            for text in ("{broken", "null", "[]", '{"enabled": true, "enabled": false}'):
                path.write_text(text, encoding="utf-8")
                result = scoring.evaluate(row(), True, scoring.load_config(path))
                self.assertEqual(result["status"], "configuration_error")

    def test_invalid_or_insufficient_data_never_remaps_components(self):
        for key, value in (("eye_perclos_pct", -1), ("eye_perclos_pct", 101),
                           ("eye_perclos_pct", float("nan")), ("tes_a_n_correct", True),
                           ("tes_a_n_total", 0), ("tes_a_n_correct", 5),
                           ("tes_a_n_correct", 2.5), ("tes_a_rt_correct_median_ms", "300"),
                           ("tes_a_rt_correct_median_ms", float("inf")),
                           ("tes_a_rt_correct_median_ms", 0), ("valid", False),
                           ("eye_gate_verdict", "GAGAL"), ("eye_fps", 2),
                           ("tes_a_n_error", 3), ("protocol", {"label": "other"})):
            with self.subTest(key=key, value=value):
                source = row()
                source[key] = value
                result = self.project(source)
                self.assertEqual(result["status"], "invalid_data")
                self.assertIsNone(result["score"])
                self.assertIsNone(result["components"])
        for source in (row(tes_a_n_correct=0, tes_a_n_error=4, tes_a_rt_correct_median_ms=None),
                       row(tes_a_n_correct=None), row(tes_a_rt_correct_median_ms=None)):
            self.assertEqual(self.project(source)["status"], "insufficient_data")
        config = dict(calibration(), min_correct=4)
        self.assertEqual(self.project(config=config)["status"], "insufficient_data")
        source = row(eye_signal_notes=["pose ambiguous"])
        import results_store
        projected = results_store.public_result(source, "session_x.json", config=calibration())
        self.assertEqual(projected["scoring"]["status"], "scored")
        self.assertIn("pose ambiguous", projected["warnings"])
        self.assertEqual(self.project()["calibration_id"], self.project()["calibration_id"])
        changed = dict(calibration(), rt_slow_ms=900)
        self.assertNotEqual(self.project()["calibration_id"], self.project(config=changed)["calibration_id"])

    def test_trend_prior_sessions_cutoff_dedup_and_provenance(self):
        import results_store
        import scoring
        config = calibration()
        target = results_store.public_result(row(session_id="TARGET", saved_at="2026-10-20T12:00:00"),
                                             "session_target.json", config=config)
        prior = [results_store.public_result(row(session_id=f"P{i}", saved_at=f"2026-10-{i + 1:02d}T12:00:00",
                                                 eye_perclos_pct=i * 2), f"session_{i}.json", config=config)
                 for i in range(7)]
        self.assertTrue(hasattr(scoring, "trend_for"), "read-only trend required")
        result = scoring.trend_for(target, prior)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["n_sessions"], 8)
        self.assertEqual(result["score"], sum(r["scoring"]["score"] for r in prior[-4:]+[target]) / 5)
        self.assertEqual(scoring.trend_for(target, prior[:5])["status"], "insufficient_data")
        excluded = []
        for change in ({"nim": "other"}, {"development": True}, {"valid": False},
                       {"saved_at": "2026-10-21T12:00:00"}, {"saved_at": target["saved_at"]},
                       {"saved_at": "bad"}, {"saved_at": "2026-01-01T12:00:00Z"},
                       {"session_id": "TARGET"}, {"session_id": None}):
            excluded.append(dict(prior[0], session_id="EXCLUDED" + str(len(excluded)), **change) if "session_id" not in change
                            else dict(prior[0], **change))
        for change in ({"calibration_id": "other"}, {"status": "invalid_data"}, {"score": float("nan")}):
            excluded.append(dict(prior[0], session_id="E" + str(len(excluded)), scoring=dict(prior[0]["scoring"], **change)))
        self.assertEqual(scoring.trend_for(target, prior + excluded), result)
        # All conflicting copies of a session ID are excluded, not arbitrarily selected.
        self.assertEqual(scoring.trend_for(target, prior + [copy.deepcopy(prior[0])])["n_sessions"], 7)
        for change in ({"development": True}, {"nim": None}, {"saved_at": None}):
            self.assertIsNone(scoring.trend_for(dict(target, **change), prior)["score"])
        self.assertIsNone(scoring.trend_for(dict(target, scoring=self.project(config={"enabled": False})), prior)["score"])
        aware = copy.deepcopy(target)
        aware["saved_at"] += "+07:00"
        history = copy.deepcopy(prior)
        for p in history:
            p["saved_at"] += "+07:00"
        self.assertEqual(scoring.trend_for(aware, history)["status"], "ready")

    def test_read_list_csv_projection_is_read_only_and_consistent(self):
        import tempfile
        import csv
        import io
        from unittest.mock import patch
        import results_store
        import scoring
        with tempfile.TemporaryDirectory() as temp:
            runs = Path(temp)
            for i in range(9):
                source = row(session_id=f"P{i}", saved_at=f"2026-10-{i + 1:02d}T12:00:00", eye_perclos_pct=i)
                (runs / f"session_{i}.json").write_text(json.dumps(source), encoding="utf-8")
            before = {p.name: p.read_bytes() for p in runs.iterdir()}
            with patch.object(scoring, "load_config", return_value=calibration()):
                listed = results_store.list_results(runs)["results"]
                self.assertEqual(listed[0]["scoring"]["trend"]["status"], "ready")
                for result in listed:
                    self.assertEqual(result, results_store.read_record(runs, result["record_id"]))
                exported = list(csv.DictReader(io.StringIO(results_store.export_csv(listed))))
                for result, actual in zip(listed, exported):
                    score = result["scoring"]
                    self.assertEqual(actual["score"], str(score["score"]))
                    self.assertEqual(actual["scoring_status"], score["status"])
                    self.assertEqual(actual["calibration_id"], score["calibration_id"])
                    self.assertEqual(actual["trend_status"], score["trend"]["status"])
                    self.assertEqual(actual["trend_score"], "" if score["trend"]["score"] is None else str(score["trend"]["score"]))
            self.assertEqual(before, {p.name: p.read_bytes() for p in runs.iterdir()})

    def test_malformed_and_development_records_fail_closed(self):
        import results_store
        for key in ("tes_a_n_total", "tes_a_n_correct", "eye_perclos_pct", "tes_a_n_invalid"):
            source = row(**{key: 10 ** 400})
            result = results_store.public_result(source, "session_bad.json", config=calibration())
            self.assertEqual(result["scoring"]["status"], "invalid_data")
            json.dumps(result, allow_nan=False)
        for change in ({"development": True}, {"test_run": True}, {"nim": "TEST-person"},
                       {"session_id": "TEST-session"}, {"test_run": "true"}):
            result = results_store.public_result(row(**change), "session_dev.json", config=calibration())
            self.assertTrue(result["development"])
        source = row(tes_a_n_invalid=None, tes_a_n_total=8)
        self.assertNotEqual(self.project(source)["status"], "scored")
        # Input mappings, including any old scoring snapshot, are not modified/trusted.
        source = row(scoring={"status": "scored", "score": 100, "calibration_id": "old"})
        before = copy.deepcopy(source)
        self.assertNotEqual(self.project(source)["calibration_id"], "old")
        self.assertEqual(source, before)


if __name__ == "__main__":
    unittest.main()
