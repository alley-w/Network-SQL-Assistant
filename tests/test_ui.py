import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class UITests(unittest.TestCase):
    def start(self):
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "ui.py")).run()
        self.assertFalse(app.exception)
        return app

    def test_load_without_model_call(self):
        with patch("network_sql.ui.generate_sql") as model:
            self.start()
            model.assert_not_called()

    def test_generate_review_execute_and_edit(self):
        with patch("network_sql.ui.generate_sql", return_value="SELECT COUNT(*) AS device_count FROM devices;") as model:
            app = self.start()
            app.text_area[0].input("How many devices?").run()
            app.button[0].click().run()
            self.assertEqual(model.call_count, 1)
            self.assertEqual(len(app.dataframe), 0)
            app.run()
            self.assertEqual(model.call_count, 1)
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 6)
            self.assertEqual(model.call_count, 1)
            app.text_area[0].input("How many sites?").run()
            self.assertEqual(len(app.dataframe), 0)
            self.assertEqual(len(app.button), 1)
            self.assertFalse(app.exception)

    def test_correction_requires_another_review(self):
        with patch("network_sql.ui.generate_sql", side_effect=[
            "SELECT wrong_column FROM devices", "SELECT count(*) AS n FROM devices"
        ]) as model:
            app = self.start()
            app.text_area[0].input("Count devices").run()
            app.button[0].click().run()
            app.button[1].click().run()
            self.assertEqual(model.call_count, 1)
            app.button[2].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(model.call_count, 2)
            self.assertFalse(app.dataframe)
            self.assertIn("count(*)", app.code[1].value)
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 6)
            self.assertEqual(model.call_count, 2)

    def test_review_shows_the_question_day_bounds_and_example_queries(self):
        with patch("network_sql.ui.generate_sql", return_value="SELECT COUNT(*) FROM device_metrics"):
            app = self.start()
            app.text_area[0].input("How many samples on November 3, 2026 UTC?").run()
            app.button[0].click().run()
        self.assertFalse(app.exception)
        shown = [m.value for m in app.markdown]
        self.assertTrue(any(v.startswith("How many samples on November 3, 2026 UTC?") and "2026-11-04 00:00:00" in v for v in shown))
        self.assertTrue(any("UNSUPPORTED" in t.value and "Example questions" in t.value for t in app.text))

    def test_missing_date_skips_model(self):
        with patch("network_sql.ui.generate_sql") as model:
            app = self.start()
            app.text_area[0].input("CPU yesterday?").run()
            app.button[0].click().run()
            model.assert_not_called()
            self.assertIn("reference-date", app.warning[0].value)

    def test_unsupported_and_api_error(self):
        with patch("network_sql.ui.generate_sql", return_value="UNSUPPORTED"):
            app = self.start()
            app.text_area[0].input("Which interfaces are overloaded?").run()
            app.button[0].click().run()
            self.assertEqual(len(app.button), 1)
        with patch("network_sql.ui.generate_sql", side_effect=ValueError("Model service returned HTTP 429")):
            app.checkbox(key="fresh_answer").check().run()
            app.button[0].click().run()
            self.assertIn("429", app.warning[0].value)
            self.assertFalse(app.exception)

    def test_write_attempt_is_rejected(self):
        with patch("network_sql.ui.generate_sql", return_value="DELETE FROM devices;"):
            app = self.start()
            app.text_area[0].input("Count devices").run()
            app.button[0].click().run()
            app.button[1].click().run()
            self.assertIn("rejected", app.error[0].value)
            self.assertFalse(app.exception)


class WorkspaceTests(unittest.TestCase):
    def test_data_preview_uses_no_model_and_switches_tables(self):
        def page():
            from pathlib import Path
            from network_sql.database import seed
            from network_sql.views import explore_data
            seed(Path('data/network.db'))
            explore_data()
        with patch('network_sql.llm.generate_sql') as model:
            app = AppTest.from_function(page).run()
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric], ['3', '6', '1008'])
            self.assertEqual(len(app.dataframe[0].value), 3)
            app.selectbox[0].select('device_metrics').run()
            self.assertEqual(len(app.dataframe[0].value), 20)
            self.assertFalse(app.exception)
            model.assert_not_called()

    def test_paired_execution_reports(self):
        def page():
            from network_sql.views import evaluation_results
            evaluation_results()
        with patch("network_sql.llm.generate_sql") as model:
            app = AppTest.from_function(page).run()
            app.toggle[1].set_value(True).run()
            self.assertFalse(app.exception)
            self.assertEqual(list(app.dataframe[0].value["After correction"]), ["21 / 40", "23 / 40"])
            self.assertEqual(len(app.dataframe[1].value), 40)
            app.checkbox[0].check().run()
            self.assertEqual(len(app.dataframe[1].value), 8)
            app.selectbox[0].select("Qwen 1.5B challenge").run()
            self.assertEqual(app.metric[0].value, "1/9")
            self.assertFalse(app.exception)
            model.assert_not_called()

    def test_reports_show_saved_failures_without_model_calls(self):
        def page():
            from network_sql.views import evaluation_results
            evaluation_results()
        with patch('network_sql.llm.generate_sql') as model:
            app = AppTest.from_function(page).run()
            self.assertFalse(app.exception)
            self.assertEqual(app.metric[0].value, '5/5')
            app.checkbox[0].check().run()
            self.assertEqual(len(app.expander), 0)
            app.selectbox[0].select('Challenge baseline').run()
            self.assertEqual(app.metric[0].value, '8/9')
            self.assertEqual(len(app.expander), 1)
            self.assertFalse(app.exception)
            model.assert_not_called()


    def test_corrected_reports_show_the_first_attempt_score(self):
        def page():
            from network_sql.views import evaluation_results
            evaluation_results()
        rows = [{'question': 'Fixed', 'status': 'pass', 'generated_sql': 'SELECT 2',
                 'first_attempt': {'status': 'execution_error', 'generated_sql': 'SELECT broken'}},
                {'question': 'Right away', 'status': 'pass', 'generated_sql': 'SELECT 1'}]
        report = {'total': 2, 'passed': 2, 'accuracy': 1.0, 'results': rows, 'first_attempt_passed': 1, 'model_calls': 3}
        with patch('network_sql.views.load_report', return_value=report):
            app = AppTest.from_function(page).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value, '2/2')
        self.assertIn('First attempt: 1/2 · After one correction: 2/2 · Model calls: 3', [c.value for c in app.caption])
        self.assertIn('SELECT broken', [c.value for c in app.code])


class GuidedDemoTests(unittest.TestCase):
    def start(self):
        return AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'ui.py')).run()

    def test_guided_orion_demo_runs_without_model(self):
        with patch('network_sql.ui.generate_sql', side_effect=AssertionError('No API calls')) as model:
            app = self.start()
            app.selectbox(key='dataset').select('SolarWinds Orion demo').run()
            self.assertFalse(app.exception)
            self.assertEqual(app.radio[0].value, 'Guided offline demo')
            app.button[0].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 3)
            self.assertIn('verified', app.success[0].value)
            app.run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 3)
            self.assertEqual(len(app.get('download_button')), 1)
            from network_sql.demo import demo_cases
            unsupported = next(case['question'] for case in demo_cases() if case['id'] == 'instant_peak')
            app.selectbox(key='demo_question').select(unsupported).run()
            self.assertEqual(len(app.button), 0)
            self.assertEqual(len(app.dataframe), 0)
            self.assertIn('cannot be answered', app.warning[0].value)
            model.assert_not_called()

    def test_switching_dataset_clears_answer_and_sessions_stay_independent(self):
        with patch('network_sql.ui.generate_sql', return_value='SELECT COUNT(*) FROM devices'):
            app = self.start()
            app.text_area[0].input('Count devices').run()
            app.button[0].click().run()
            app.button[1].click().run()
            self.assertEqual(app.dataframe[0].value.iloc[0, 0], 6)
            other = self.start()
            app.selectbox(key='dataset').select('SolarWinds Orion demo').run()
            self.assertNotIn('answer', app.session_state)
            self.assertNotIn('result', app.session_state)
            self.assertEqual(other.selectbox(key='dataset').value, 'Synthetic SQL lab')
            app.selectbox(key='dataset').select('Synthetic SQL lab').run()
            self.assertEqual(len(app.dataframe), 0)
            self.assertEqual(len(app.button), 1)
            self.assertFalse(app.exception)


class OverviewTests(unittest.TestCase):
    def test_orion_summary_filters_chart_and_empty_date_range(self):
        from datetime import date
        def page():
            from network_sql.dashboard import overview
            overview()
        with patch('network_sql.llm.generate_sql', side_effect=AssertionError('No model calls')):
            app = AppTest.from_function(page)
            app.session_state.dataset = 'SolarWinds Orion demo'
            app.run()
            self.assertFalse(app.exception)
            self.assertEqual([m.value for m in app.metric], ['6', '3', '64.33%', '3'])
            self.assertEqual(app.selectbox(key='overview_site').value,0)
            self.assertEqual(app.selectbox(key='overview_device').value,0)
            self.assertEqual(len(app.dataframe[0].value), 6)
            app.selectbox(key='overview_site').select(1).run()
            self.assertEqual(app.metric[0].value, '4')
            app.selectbox(key='overview_device').select(101).run()
            self.assertEqual(app.metric[0].value, '2')
            app.radio[0].set_value('Memory').run()
            self.assertFalse(app.exception)
            app.date_input[0].set_value((date(2026,11,2),date(2026,11,2))).run()
            self.assertEqual(app.metric[0].value, '0')
            self.assertEqual(len(app.dataframe), 0)
            self.assertTrue(any('does not establish downtime' in info.value for info in app.info))


class GenerationReuseTests(unittest.TestCase):
    def test_repeat_generate_reuses_sql_and_fresh_opt_in_calls_model(self):
        with patch('network_sql.ui.generate_sql', return_value='SELECT COUNT(*) FROM devices') as model:
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / 'ui.py')).run()
            app.text_area[0].input('Count devices').run()
            app.button[0].click().run()
            app.button[0].click().run()
            self.assertEqual(model.call_count, 1)
            self.assertTrue(any('No new model request' in item.value for item in app.caption))
            app.checkbox(key='fresh_answer').check().run()
            app.button[0].click().run()
            self.assertEqual(model.call_count, 2)
            app.selectbox(key='dataset').select('SolarWinds Orion demo').run()
            self.assertNotIn('generation_cache', app.session_state)


class ImportPageTests(unittest.TestCase):
    def test_upload_callback_selects_new_dataset_before_widgets_rerun(self):
        import io
        import tempfile
        from network_sql.uploads import import_uploads
        fixtures = Path(__file__).resolve().parents[1] / 'network_sql' / 'fixtures'
        # Mimic a normalized upload using the adapter's shared export contract.
        from network_sql.adapters.solarwinds import normalize
        import json
        payload = normalize(json.loads((fixtures/'orion_nodes_simulated.json').read_text()), json.loads((fixtures/'orion_history_simulated.json').read_text()))
        upload = io.BytesIO(json.dumps(payload).encode())
        def page():
            import streamlit as st
            from network_sql.datasets import dataset_options
            from network_sql.import_view import import_data
            st.selectbox('Dataset', dataset_options(), key='dataset')
            import_data()
        with tempfile.TemporaryDirectory() as directory:
            def save(kind, files, simulated=False):
                return import_uploads(kind, files, directory=directory, simulated=simulated)
            with patch('network_sql.import_view.st.file_uploader', return_value=upload), patch('network_sql.import_view.import_uploads', side_effect=save), patch('network_sql.llm.generate_sql') as model:
                app = AppTest.from_function(page).run()
                self.assertFalse(app.exception)
                app.button[0].click().run()
                self.assertFalse(app.exception)
                self.assertEqual(app.selectbox(key='dataset').value, 'Imported this session')
                self.assertIn('3 devices', app.success[0].value)
                self.assertTrue(Path(app.session_state.uploaded_snapshot).exists())
                model.assert_not_called()

    def test_invalid_report_displays_warning(self):
        import tempfile
        def page():
            from network_sql.views import evaluation_results
            evaluation_results()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'benchmarks').mkdir()
            (root/'benchmarks'/'baseline.json').write_text('{"total": true, "passed": 1, "results": [null]}')
            with patch('network_sql.views.ROOT', root):
                app = AppTest.from_function(page).run()
            self.assertFalse(app.exception)
            self.assertIn('could not be read', app.warning[0].value)
            self.assertEqual(len(app.metric), 0)


class ResultColumnTests(unittest.TestCase):
    def test_join_with_repeated_column_names_renders_and_downloads(self):
        sql='SELECT d.id, s.id FROM devices d JOIN sites s ON s.id=d.site_id ORDER BY d.id LIMIT 2'
        with patch('network_sql.ui.generate_sql',return_value=sql):
            app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'ui.py')).run()
            app.text_area[0].input('Show device and site identifiers').run()
            app.button[0].click().run()
            app.button[1].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(list(app.dataframe[0].value.columns),['id','id (2)'])
            self.assertEqual(app.dataframe[0].value.values.tolist(),[[1,1],[2,1]])
            self.assertEqual(len(app.get('download_button')),1)


if __name__ == '__main__':
    unittest.main()
