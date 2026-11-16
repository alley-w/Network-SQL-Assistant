import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest


class OperationsPageTests(unittest.TestCase):
    def test_alert_filters_and_empty_severity(self):
        def page():
            from network_sql.operations_view import alert_analysis
            alert_analysis()
        with patch('network_sql.llm.generate_sql',side_effect=AssertionError('No model requests')):
            app=AppTest.from_function(page);app.session_state.dataset='SolarWinds operations demo';app.run()
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric],['12','3','2','7.83 min'])
            app.selectbox(key='ops_state').select('Open and unacknowledged').run()
            self.assertEqual(app.metric[0].value,'2')
            self.assertEqual(len(app.dataframe[0].value),2)
            app.selectbox(key='ops_severity').select('info').run()
            self.assertEqual(app.metric[0].value,'0')
            self.assertFalse(app.exception)

    def test_quality_thresholds_units_and_unknown_latency(self):
        def page():
            from network_sql.operations_view import network_quality
            network_quality()
        app=AppTest.from_function(page);app.session_state.dataset='SolarWinds operations demo';app.run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value,'1171')
        self.assertEqual(app.metric[2].value,'3')
        self.assertEqual(app.metric[3].value,'4')
        app.radio(key='quality_metric').set_value('Packet loss').run()
        self.assertFalse(app.exception)
        app.selectbox(key='quality_device').select(303).run()
        self.assertEqual(len(app.metric),0)
        self.assertTrue(any('No network-quality records' in item.value for item in app.info))

    def test_legacy_snapshot_shows_unavailable_not_zero_alerts(self):
        def page():
            from network_sql.operations_view import alert_analysis
            alert_analysis()
        app=AppTest.from_function(page).run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric),0)
        self.assertTrue(any('no alert lifecycle export' in item.value for item in app.info))

    def test_guided_operational_question_runs_without_model_and_clears_on_dataset_change(self):
        from pathlib import Path
        with patch('network_sql.ui.generate_sql',side_effect=AssertionError('No model requests')) as model:
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'ui.py')).run()
            app.selectbox(key='dataset').select('SolarWinds operations demo').run()
            self.assertFalse(app.exception)
            self.assertEqual(app.radio(key='question_mode').value,'Guided offline demo')
            self.assertIn('unacknowledged',app.selectbox(key='demo_question').value)
            app.button[0].click().run()
            self.assertEqual(len(app.dataframe[0].value),2)
            app.selectbox(key='dataset').select('Synthetic SQL lab').run()
            self.assertNotIn('demo_result',app.session_state)
            self.assertEqual(len(app.dataframe),0)
            model.assert_not_called()
