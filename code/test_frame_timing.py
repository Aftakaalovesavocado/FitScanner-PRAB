"""Regresi dasar waktu, tanpa kamera atau data peserta."""
import unittest
import numpy as np
import analyzer as a
from pipeline import quality_gate

class FrameClockTests(unittest.TestCase):
    def setUp(self):
        ear = np.full(100, .3)
        for i in (15,45,70): ear[i:i+3] = (.06,.23,.32)  # keluar melewati ambang buka yang ketat
        self.lms = a._lms_from_ear(ear)
        self.dt = np.full(99,.1); self.dt[[15,45,70]] = [.06,.11,.14]
        self.t = np.r_[0,np.cumsum(self.dt)]

    def run_clock(self, t=None):
        return a.analyze(self.lms, fps=30, fps_mean=8.39, frame_times_s=self.t if t is None else t)

    def test_variable_intervals_not_nominal_or_mean(self):
        r=self.run_clock(); self.assertEqual(r['blink_count'],3)
        self.assertEqual(r['time_basis'],'frame_read_monotonic'); self.assertAlmostEqual(r['blink_dur_mean_ms'],(.06+.11+.14)*1000/3,places=2)
        self.assertAlmostEqual(r['window_s'],sum(self.dt),places=3)
        self.assertAlmostEqual(r['perclos_pct'],100*(.06+.11+.14)/sum(self.dt),places=3)
        self.assertEqual(quality_gate({'fps_measured':8.39,'landmark_valid_frac':1.0})['verdict'],'GAGAL')

    def test_legacy_does_not_mix_rates(self):
        r=a.analyze(self.lms,30,8.39); self.assertEqual(r['blink_count'],3); self.assertAlmostEqual(r['blink_dur_mean_ms'],1000/8.39,places=2); self.assertEqual(r['time_basis'],'fps_mean_estimate')

    def test_invalid_clock_never_falls_back_silently(self):
        for bad in (self.t[:-1],np.full(100,np.nan),np.zeros(100),self.t[::-1]):
            with self.subTest(), self.assertRaises(ValueError): self.run_clock(bad)

    def test_pause_not_long_closure(self):
        t=self.t.copy(); t[16:]+=2; r=self.run_clock(t); self.assertEqual(r['closure_count'],0); self.assertEqual(r['blink_count'],2); self.assertEqual(r['timing_gap_count'],1)

    def test_missing_and_edges(self):
        self.lms[16]=np.nan; self.lms[:2]=self.lms[45]; self.lms[-3:]=self.lms[70]; r=self.run_clock(); self.assertEqual(r['blink_count'],2); self.assertLess(r['window_valid_s'],r['window_s'])

    def test_capture_clock_and_summary_end_to_end(self):
        import json, tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from unittest.mock import patch
        import cv2, capture
        from uji_kedip_v2 import summarize
        # Perangkat uji deterministik: durasi baca berubah, inferensi 10 ms, cleanup 2 s.
        now = [0.0]; read_at=[]
        class Camera:
            def get(self, _): return 30.0
            def read(self):
                now[0] += (.07,.12,.09)[len(read_at)%3]; read_at.append(now[0]); return True,np.zeros((8,8,3),np.uint8)
        class Model:
            def detect_for_video(self, img, ts):
                now[0] += .01; return SimpleNamespace(face_landmarks=[[SimpleNamespace(x=.25,y=.5)]])
            def close(self): now[0] += 2
        with tempfile.TemporaryDirectory() as d, patch.object(capture,'get_camera',return_value=(Camera(),0)), patch.object(capture,'make_landmarker',return_value=(Model(),None)), patch.object(capture,'time',SimpleNamespace(perf_counter=lambda:now[0])):
            prefix=Path(d)/'rekam'
            meta=capture.run_capture(.55,str(prefix),progress=False,countdown=False)
            saved=json.loads(prefix.with_suffix('.json').read_text())
            self.assertEqual((meta['width'],meta['height']),(8,8))
            np.testing.assert_allclose(np.load(prefix.with_suffix('.npy'))[0,0],(2.,4.))
            np.testing.assert_allclose(saved['frame_times_s'],read_at)
            self.assertEqual(meta['n_frames'],len(read_at)); self.assertAlmostEqual(meta['duration_wall_s'],read_at[-1]+.01,places=2)
            r=json.loads(summarize(prefix, None)); self.assertEqual(r['time_basis'],'frame_read_monotonic'); self.assertIsNone(r['manual']); self.assertEqual(r['kualitas'],'GAGAL')
            self.assertEqual(np.loadtxt(prefix.parent/'ear.csv',skiprows=1,delimiter=',').shape,(len(read_at),3))

    def test_gate_and_missing_clock(self):
        from pipeline import analyze_capture
        for meta in ({'fps_reported':30}, {'fps_measured':8.39,'frame_clock':'host_monotonic_after_read'}):
            with self.assertRaises(ValueError): analyze_capture(self.lms,meta)

if __name__=='__main__': unittest.main()
