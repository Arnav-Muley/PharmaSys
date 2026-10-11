"""Offline regression tests: no provider credentials or network are required."""

from datetime import date, timedelta
from io import StringIO
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from forecasting import (calculate_reorder, daily_sales_series, predict_demand,
                         training_features)
from forecasting_routes import build_forecast, load_forecast_data
from restocking_explanations import (ExplanationChoice, ExplanationChoices,
                                     add_default_explanations, add_genai_explanations,
                                     apply_choices)
from weather import get_weather, weather_adjustment


TODAY = date(2026, 10, 4)


def item_fixture():
    return {"medicine_id": 1, "medicine_name": "ORS Sachet", "category": "ORS",
            "current_stock": 28, "usable_stock": 18, "predicted_demand": 25,
            "weather_adjusted_demand": 32, "reorder_level": 10,
            "recommended_reorder_quantity": 14, "target_stock": 32,
            "weather_multiplier": 1.25, "weather_reason": "Hot weather rule applied.",
            "method": "random_forest"}


class DemandTests(unittest.TestCase):
    def test_no_history_is_zero_and_level_still_sets_minimum(self):
        forecast = predict_demand([], TODAY)
        self.assertEqual(forecast["predicted_demand"], 0)
        self.assertEqual(forecast["method"], "no_sales_history")
        self.assertEqual(len(forecast["daily_predictions"]), 7)
        self.assertEqual(calculate_reorder(0, 3, 10)["recommended_reorder_quantity"], 7)

    def test_missing_sale_days_are_zero_and_today_is_excluded(self):
        records = [{"sale_date": TODAY - timedelta(days=3), "quantity": 9},
                   {"sale_date": TODAY, "quantity": 1000}]
        series = daily_sales_series(records, TODAY)
        self.assertEqual(series.tolist(), [9, 0, 0])
        self.assertEqual(predict_demand(records, TODAY)["predicted_demand"], 21)

    def test_features_cannot_see_same_day_target(self):
        records = [{"sale_date": TODAY - timedelta(days=40 - i), "quantity": i}
                   for i in range(40)]
        series = daily_sales_series(records, TODAY)
        original = training_features(series)
        series.iloc[-1] = 9999
        modified = training_features(series)
        self.assertEqual(original.iloc[-1].to_dict(), modified.iloc[-1].to_dict())

    def test_random_forest_repeatable_and_constant_series_has_correct_total(self):
        records = [{"sale_date": TODAY - timedelta(days=i), "quantity": 4}
                   for i in range(1, 121)]
        first = predict_demand(records, TODAY)
        self.assertEqual(first, predict_demand(records, TODAY))
        self.assertEqual(first["method"], "random_forest")
        self.assertEqual(first["history_days"], 120)
        self.assertEqual(first["predicted_demand"], 28)

    def test_reorder_is_application_arithmetic_and_never_negative(self):
        self.assertEqual(calculate_reorder(25, 18, 10, 1.25),
                         {"weather_adjusted_demand": 32, "target_stock": 32,
                          "recommended_reorder_quantity": 14})
        self.assertEqual(calculate_reorder(25, 100, 10)["recommended_reorder_quantity"], 0)


class WeatherTests(unittest.TestCase):
    def setUp(self):
        with patch("weather._cache", {}) as _:
            pass
        # Explicit reset keeps provider mock cases independent.
        from weather import _cache
        _cache.clear()

    def test_missing_coordinates_does_not_make_request(self):
        with patch("weather.urlopen") as request:
            self.assertEqual(get_weather(None, None, TODAY)["status"], "missing_location")
            request.assert_not_called()

    def test_provider_failure_keeps_forecast_unadjusted(self):
        with patch("weather.urlopen", side_effect=URLError("offline")):
            weather = get_weather(18.5, 73.8, TODAY)
        self.assertEqual(weather["status"], "unavailable")
        self.assertEqual(weather_adjustment("ORS", weather)[0], 1)

    def test_success_uses_matching_dates_and_cache(self):
        body = {"daily": {
            "time": [(TODAY + timedelta(days=i)).isoformat() for i in range(7)],
            "temperature_2m_max": [34] * 7,
            "temperature_2m_min": [22] * 7,
            "precipitation_sum": [2, 3, 1, 0, 0, 0, 0]}}
        with patch("weather.urlopen", return_value=StringIO(json.dumps(body))) as request:
            weather = get_weather(18.5, 73.8, TODAY)
            self.assertEqual(get_weather(18.5, 73.8, TODAY), weather)
            self.assertEqual(request.call_count, 1)
        self.assertEqual(weather_adjustment("ORS", weather)[0], 1.25)
        self.assertEqual(weather_adjustment("cold/cough medicines", weather)[0], 1.10)
        self.assertEqual(weather_adjustment("antibiotics", weather)[0], 1)

    def test_incomplete_or_misaligned_response_falls_back(self):
        body = {"daily": {"time": [], "temperature_2m_max": [None] * 7}}
        with patch("weather.urlopen", return_value=StringIO(json.dumps(body))):
            self.assertEqual(get_weather(18.5, 73.8, TODAY)["status"], "unavailable")

    def test_cold_and_rain_rules_do_not_compound(self):
        weather = {"status": "available", "average_max_temperature_c": 20,
                   "average_min_temperature_c": 12, "rainy_days": 5}
        self.assertEqual(weather_adjustment("cold/cough", weather)[0], 1.2)


class ExplanationTests(unittest.TestCase):
    def test_missing_credentials_falls_back_without_touching_values(self):
        item = item_fixture()
        before = dict(item)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(add_genai_explanations([item]), "not_configured")
        for key, value in before.items():
            self.assertEqual(item[key], value)
        self.assertIn("18 usable", item["explanation"])
        self.assertIn("10 expired", item["explanation"])
        self.assertEqual(item["explanation_source"], "business_rules")

    def test_hallucinated_quantity_sentence_rejected(self):
        item = item_fixture()
        add_default_explanations([item])
        before = dict(item)
        choices = ExplanationChoices(explanations=[ExplanationChoice(
            medicine_id=1, sentence_keys=["stock", "demand", "reorder", "Order 999 units."])])
        self.assertFalse(apply_choices([item], choices))
        self.assertEqual(item, before)

    def test_foreign_id_and_missing_core_facts_rejected(self):
        for medicine_id, keys in [(2, ["stock", "demand", "reorder"]), (1, ["stock"])]:
            choices = ExplanationChoices(explanations=[ExplanationChoice(
                medicine_id=medicine_id, sentence_keys=keys)])
            self.assertFalse(apply_choices([item_fixture()], choices))

    def test_valid_genai_selection_only_renders_application_values(self):
        item = item_fixture()
        before = dict(item)
        choices = ExplanationChoices(explanations=[ExplanationChoice(
            medicine_id=1, sentence_keys=["reorder", "stock", "demand", "weather"])])
        self.assertTrue(apply_choices([item], choices))
        for key, value in before.items():
            self.assertEqual(item[key], value)
        self.assertTrue(item["explanation"].startswith("The application recommends ordering 14 units"))
        self.assertEqual(item["explanation_source"], "openai_grounded")

    def test_api_failure_falls_back(self):
        item = item_fixture()
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "test-model"}), \
                patch("openai.OpenAI", side_effect=RuntimeError("offline")):
            self.assertEqual(add_genai_explanations([item]), "unavailable")
        self.assertEqual(item["recommended_reorder_quantity"], 14)
        self.assertEqual(item["explanation_source"], "business_rules")

    def test_sdk_receives_only_relevant_facts_and_no_storage(self):
        choices = ExplanationChoices(explanations=[ExplanationChoice(
            medicine_id=1, sentence_keys=["stock", "demand", "reorder"])])
        client = MagicMock()
        client.responses.parse.return_value = SimpleNamespace(output_parsed=choices)
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key", "OPENAI_MODEL": "test-model"}), \
                patch("openai.OpenAI") as sdk:
            sdk.return_value.__enter__.return_value = client
            self.assertEqual(add_genai_explanations([item_fixture()]), "available")
        args = client.responses.parse.call_args.kwargs
        self.assertFalse(args["store"])
        self.assertEqual(args["model"], "test-model")
        self.assertNotIn("pharmacy_id", args["input"])
        self.assertNotIn("test-key", args["input"])


class ForecastRouteTests(unittest.TestCase):
    def test_expired_stock_does_not_reduce_reorder(self):
        pharmacy = {"today": TODAY, "pharmacy_name": "A", "latitude": None, "longitude": None}
        medicine = {"medicine_id": 1, "medicine_name": "ORS", "category": "ORS",
                    "reorder_level": 10, "current_stock": 500, "usable_stock": 3}
        with patch("forecasting_routes.load_forecast_data", return_value=(pharmacy, [medicine], [])) as load:
            result = build_forecast(42)
        load.assert_called_once_with(42)
        self.assertEqual(result["medicines"][0]["recommended_reorder_quantity"], 7)
        self.assertEqual(result["forecast_start"], "2026-10-04")
        self.assertEqual(result["forecast_end"], "2026-10-10")

    def test_queries_derive_tenant_from_user_then_scope_history_and_stock(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (71, "Tenant A", None, None, TODAY)
        cursor.fetchall.side_effect = [[], []]
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        with patch("forecasting_routes.get_connection") as get_connection:
            get_connection.return_value.__enter__.return_value = connection
            load_forecast_data(42)
        calls = cursor.execute.call_args_list
        self.assertEqual(calls[1].args[1], (42,))
        self.assertEqual(calls[2].args[1], (71, 71, 71))
        self.assertEqual(calls[3].args[1], (71, 365))
        self.assertIn("WHERE user_id = %s", calls[1].args[0])
        self.assertIn("WHERE m.pharmacy_id = %s", calls[2].args[0])
        self.assertIn("WHERE s.pharmacy_id = %s", calls[3].args[0])


if __name__ == "__main__":
    unittest.main()
