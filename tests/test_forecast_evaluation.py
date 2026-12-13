"""Offline backtest regression tests; no configuration, database or services."""
from datetime import date, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from forecast_evaluation import evaluate_demand, metrics


TODAY = date(2026, 10, 23)


def history(days, quantity):
    return [{'sale_date': TODAY - timedelta(days=i), 'quantity': quantity}
            for i in range(days, 0, -1)]


class ForecastEvaluationTests(unittest.TestCase):
    def test_each_fold_trains_only_on_past_and_excludes_unfinished_future_days(self):
        records = history(90, 2)
        records += [{'sale_date': TODAY, 'quantity': 9999},
                    {'sale_date': TODAY + timedelta(days=1), 'quantity': 9999}]
        origins = []

        def predict(training, origin):
            self.assertTrue(training)
            self.assertTrue(all(r['sale_date'] < origin for r in training))
            origins.append(origin)
            return {'method': 'test_forecaster', 'predicted_demand': 14}

        with patch('forecast_evaluation.predict_demand', side_effect=predict):
            result = evaluate_demand(records, TODAY)
        self.assertEqual(origins, [TODAY - timedelta(days=d) for d in (28, 21, 14, 7)])
        self.assertEqual([f['actual_units'] for f in result['folds']], [14] * 4)
        self.assertEqual([f['baseline_units'] for f in result['folds']], [14] * 4)
        for first, second in zip(result['folds'], result['folds'][1:]):
            self.assertEqual(date.fromisoformat(first['end']) + timedelta(days=1),
                             date.fromisoformat(second['start']))
        self.assertEqual(result['folds'][-1]['end'], (TODAY - timedelta(days=1)).isoformat())

    def test_constant_history_matches_live_forecaster_and_baseline(self):
        result = evaluate_demand(history(100, 4), TODAY)
        self.assertEqual(result['status'], 'evaluated')
        self.assertEqual([f['method'] for f in result['folds']], ['random_forest'] * 4)
        self.assertEqual([f['predicted_units'] for f in result['folds']], [28] * 4)
        self.assertEqual(result['model'], result['baseline'])
        self.assertEqual(result['model']['mae'], 0)
        self.assertEqual(result['model']['actual_units'], 112)
        self.assertIsNone(result['mae_improvement_percent'])

    def test_sparse_history_keeps_zero_days_in_the_recent_average(self):
        # Only two sales within 35 calendar days. Only the last fold is eligible.
        records = [{'sale_date': TODAY - timedelta(days=35), 'quantity': 3},
                   {'sale_date': TODAY - timedelta(days=10), 'quantity': 14}]
        result = evaluate_demand(records, TODAY)
        self.assertEqual(len(result['folds']), 1)
        fold = result['folds'][0]
        self.assertEqual(fold['history_days'], 28)
        self.assertEqual(fold['method'], 'recent_average')
        self.assertEqual(fold['baseline_units'], 7)
        self.assertEqual(fold['predicted_units'], 7)
        self.assertEqual(fold['actual_units'], 0)
        self.assertEqual(result['model']['mae'], 7)
        self.assertIsNone(result['model']['wape_percent'])

    def test_no_eligible_history_has_no_fabricated_scores(self):
        for records in ([], history(20, 5)):
            with self.subTest(rows=len(records)):
                result = evaluate_demand(records, TODAY)
                self.assertEqual(result['status'], 'insufficient_history')
                self.assertEqual(result['folds'], [])
                self.assertIsNone(result['model'])
                self.assertIsNone(result['baseline'])
                self.assertIsNone(result['mae_improvement_percent'])

    def test_all_zero_sales_has_zero_errors_but_undefined_percentage(self):
        result = evaluate_demand(history(60, 0), TODAY)
        self.assertEqual(result['status'], 'evaluated')
        for name in ('model', 'baseline'):
            self.assertEqual(result[name]['mae'], 0)
            self.assertEqual(result[name]['rmse'], 0)
            self.assertEqual(result[name]['bias'], 0)
            self.assertEqual(result[name]['actual_units'], 0)
            self.assertIsNone(result[name]['wape_percent'])
        self.assertIsNone(result['mae_improvement_percent'])

    def test_weekly_metrics_and_direction_of_bias(self):
        self.assertEqual(metrics([10, 0], [7, 4]), {
            'mae': 3.5, 'rmse': 3.536, 'bias': 0.5, 'wape_percent': 70.0,
            'actual_units': 10, 'predicted_units': 11, 'windows': 2,
        })
        self.assertIsNone(metrics([], []))


if __name__ == '__main__':
    unittest.main(verbosity=2)
