"""Synthetic fixtures only. Never write to real runs or open the camera."""
import unittest
from test_results_api import saved_row
import scoring

PROTOCOL = dict(n_trials=20,lapse_ms=1500,anticipatory_ms=100,fix_min_s=1,
                fix_max_s=2.6,feedback_ms=150,passive_s=30,
                colors=['MERAH','HIJAU','BIRU','KUNING'],
                positions=['ATAS','BAWAH','KIRI','KANAN'],
                keymap={'a':'MERAH','s':'KUNING','d':'HIJAU','f':'BIRU'},button_latency_ms=0)


def fixture(nim='TEST-P01', **changes):
    value=saved_row()
    value.update(nim=nim,protocol=dict(PROTOCOL),tes_a_n_total=20,tes_a_n_clean=20,
                 tes_a_n_correct=18,tes_a_n_error=2,tes_a_n_lapse=0,
                 tes_a_n_anticipatory=0,tes_a_n_invalid=0,
                 tes_a_rt_correct_median_ms=600,eye_perclos_pct=6)
    value.update(changes)
    return value


class ExperimentalScoringTests(unittest.TestCase):
    def test_equivalent_json_numbers_do_not_reject_browser_protocol(self):
        row=fixture()
        row['protocol']=dict(PROTOCOL,fix_min_s=1.0,lapse_ms=1500.0)
        self.assertEqual(scoring.evaluate(row,True,scoring.load_config())['status'],'scored')

    def test_incomplete_twenty_trial_session_never_scores(self):
        row=fixture(tes_a_n_total=5,tes_a_n_clean=5,tes_a_n_correct=5,tes_a_n_error=0)
        r=scoring.evaluate(row,True,scoring.load_config())
        self.assertEqual(r['status'],'invalid_data')
        self.assertIsNone(r['score'])

    def test_experimental_config_cannot_be_used_for_regular_participant(self):
        config=scoring.load_config(scoring.EXPERIMENT_CONFIG_PATH)
        r=scoring.evaluate(fixture('REGULAR-ID'),True,config)
        self.assertEqual(r['status'],'configuration_error')
        self.assertIsNone(r['score'])

    def test_all_five_profiles_and_only_them_use_experiment(self):
        for nim in ['TEST-P01','TEST-P02','TEST-P03','TEST-P04','TEST-P05']:
            with self.subTest(nim=nim):
                result=scoring.evaluate(fixture(nim),True,scoring.load_config())
                self.assertEqual((result['status'],result['mode']),('scored','experimental'))
        for nim in ['TEST7','0000000','P01','TEST-P01-OTHER']:
            with self.subTest(nim=nim):
                self.assertEqual(scoring.evaluate(fixture(nim),True,scoring.load_config())['status'],'uncalibrated')

    def test_insufficient_answers_and_bad_measurements_still_hide_score(self):
        for changes in [dict(tes_a_n_correct=4,tes_a_n_error=16),
                        dict(tes_a_rt_correct_median_ms=None),dict(eye_perclos_pct=None),
                        dict(eye_perclos_pct=float('nan')),dict(valid=False),
                        dict(tes_a_n_invalid=1,tes_a_n_clean=19,tes_a_n_error=1)]:
            with self.subTest(changes=changes):
                r=scoring.evaluate(fixture(**changes),True,scoring.load_config())
                self.assertIsNone(r['score'])
                self.assertEqual(r['mode'],'experimental')
        self.assertIsNone(scoring.evaluate(fixture(),False,scoring.load_config())['score'])
        self.assertEqual(scoring.evaluate(fixture(tes_a_n_correct=5,tes_a_n_error=15),True,scoring.load_config())['status'],'scored')

    def test_protocol_changes_and_boolean_numbers_fail_closed(self):
        for change in [dict(fix_min_s=True),dict(lapse_ms=1600),dict(button_latency_ms=20),dict(passive_s=10)]:
            with self.subTest(change=change):
                result=scoring.evaluate(fixture(protocol=dict(PROTOCOL,**change)),True,scoring.load_config())
                self.assertEqual(result['status'],'invalid_data')
                self.assertIsNone(result['score'])

    def test_panel_sync_provenance_does_not_break_protocol_match(self):
        """panel_timing adalah asal-usul sinkronisasi, bukan konstanta protokol."""
        provenance={'source':'gpio_pi_monotonic_estimate','latency_calibrated':False,
                    'rtt_ms':10.2,'browser_minus_pi_ms':-1566112.24}
        result=scoring.evaluate(fixture(protocol=dict(PROTOCOL,panel_timing=provenance)),
                                True,scoring.load_config())
        self.assertEqual(result['status'],'scored')
        self.assertIsNotNone(result['score'])

    def test_unknown_extra_protocol_field_still_rejected(self):
        result=scoring.evaluate(fixture(protocol=dict(PROTOCOL,panel_timing={},
                                                     extra_constant=1)),True,scoring.load_config())
        self.assertEqual(result['status'],'invalid_data')
        self.assertIsNone(result['score'])

    def test_missing_disabled_or_broken_experimental_config_never_scores(self):
        import tempfile,json
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'experiment.json'
            with patch.object(scoring,'EXPERIMENT_CONFIG_PATH',path):
                self.assertIsNone(scoring.evaluate(fixture(),True,scoring.load_config())['score'])
                for text in ['{bad',json.dumps({'enabled':False}),json.dumps({'enabled':True,'mode':'calibrated'}),json.dumps({'enabled':True,'mode':'experimental'})]:
                    path.write_text(text,encoding='utf-8')
                    self.assertIsNone(scoring.evaluate(fixture(),True,scoring.load_config())['score'])

    def test_scores_follow_expected_direction_without_reweighting(self):
        for field,values in [('tes_a_rt_correct_median_ms',[100,600,1500]),('eye_perclos_pct',[0,6,100])]:
            scores=[scoring.evaluate(fixture(**{field:value}),True,scoring.load_config())['score'] for value in values]
            self.assertEqual(scores,sorted(scores,reverse=True))

    def test_first_trial_profile_session_gets_experimental_points(self):
        r=scoring.evaluate(fixture(),True,scoring.load_config())
        self.assertEqual(r['status'],'scored')
        self.assertEqual(r['mode'],'experimental')
        self.assertEqual(r['score'],round(1+99*(18/20+(1500-600)/(1500-100)+(1-6/100))/3))
        self.assertIn('belum tervalidasi',r['status_label'])
        self.assertIn('eksperimen',r['admin_summary'].lower())
        self.assertIsNone(r['trend']['score'])


if __name__=='__main__':unittest.main()
