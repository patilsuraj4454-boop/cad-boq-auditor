"""Tests for ml_models.py and its API endpoints in app.py."""

import json
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app import create_server
from ml_models import (
    LinearRegression,
    anomalies_from_audit,
    anomalies_from_payload,
    detect_anomalies,
    historical_cost_records,
    predict_cost,
    regression_metrics,
    robust_zscores,
    score_items,
    trained_cost_model,
)

BASE = Path(__file__).resolve().parent


def room_items(areas):
    return [
        {"name": f"Room {index + 1}", "metric": "room_area",
         "value": area, "unit": "m2"}
        for index, area in enumerate(areas)
    ]


class AnomalyTest(unittest.TestCase):
    def test_planted_outlier_is_flagged_with_score_and_reason(self):
        items = room_items([10.0, 11.0, 10.5, 12.0, 11.5, 10.8, 11.2, 95.0])
        flags = detect_anomalies(items)
        self.assertEqual(len(flags), 1)
        flag = flags[0]
        self.assertEqual(flag["name"], "Room 8")
        self.assertEqual(flag["metric"], "room_area")
        self.assertGreater(flag["score"], 3.5)
        self.assertIn("median", flag["reason"])
        self.assertTrue(flag["is_anomaly"])

    def test_normal_values_are_not_flagged(self):
        items = room_items([10.0, 11.0, 10.5, 12.0, 11.5, 10.8, 11.2, 11.9])
        self.assertEqual(detect_anomalies(items), [])
        scored = score_items(items)
        self.assertEqual(len(scored), 8)
        self.assertFalse(any(entry["is_anomaly"] for entry in scored))

    def test_low_outlier_and_zero_mad_fallback(self):
        # More than half the values identical -> MAD is zero, the
        # fallback scale must still catch the odd one out.
        items = room_items([10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 1.0])
        flags = detect_anomalies(items)
        self.assertEqual([flag["value"] for flag in flags], [1.0])
        self.assertLess(flags[0]["robust_z"], 0)

    def test_small_groups_are_never_flagged(self):
        self.assertEqual(detect_anomalies(room_items([10.0, 500.0])), [])
        scored = score_items(room_items([10.0, 500.0]))
        self.assertIn("at least 4", scored[0]["reason"])

    def test_metrics_are_scored_separately(self):
        items = room_items([10.0, 11.0, 10.5, 12.0, 11.5])
        items += [
            {"name": f"Line {index}", "metric": "boq_quantity_units",
             "value": value, "unit": "units"}
            for index, value in enumerate([900.0, 950.0, 920.0, 980.0, 940.0])
        ]
        # Large BOQ quantities must not make normal rooms look odd.
        self.assertEqual(detect_anomalies(items), [])

    def test_threshold_is_configurable_and_validated(self):
        items = room_items([10.0, 11.0, 10.5, 12.0, 11.5, 10.8, 20.0])
        self.assertTrue(detect_anomalies(items, threshold=3.5))
        self.assertEqual(detect_anomalies(items, threshold=20), [])
        with self.assertRaises(ValueError):
            score_items(items, threshold=0)

    def test_robust_zscores_centre_on_median(self):
        scores = robust_zscores([1.0, 2.0, 3.0, 4.0, 100.0])
        self.assertAlmostEqual(scores[2], 0.0)
        self.assertGreater(scores[4], 10)
        self.assertEqual(robust_zscores([5.0, 5.0, 5.0]), [0.0, 0.0, 0.0])

    def test_anomalies_from_audit_result(self):
        rooms = {}
        for index, area in enumerate(
                [10.0, 11.0, 10.5, 12.0, 11.5, 10.8, 140.0]):
            side = area ** 0.5
            rooms[f"Room {index + 1}"] = {
                "area_m2": area,
                "perimeter_m": 4 * side,
                "width_m": side,
                "height_m": side,
            }
        flags = anomalies_from_audit({"rooms": rooms, "boq_items": []})
        flagged_rooms = {flag["name"] for flag in flags}
        self.assertIn("Room 7", flagged_rooms)
        self.assertTrue(all(flag["score"] >= 3.5 for flag in flags))

    def test_payload_forms(self):
        result = anomalies_from_payload(
            {"values": [10, 11, 10.5, 12, 11.5, 10.8, 90]})
        self.assertEqual(result["anomaly_count"], 1)
        self.assertEqual(result["count"], 7)

        result = anomalies_from_payload({"plan_dimensions": [
            {"name": name, "width": width, "height": 10, "unit": "ft"}
            for name, width in [
                ("A", 10), ("B", 11), ("C", 10.5), ("D", 12),
                ("E", 11.5), ("F", 60),
            ]
        ]})
        self.assertEqual(
            [flag["name"] for flag in result["anomalies"]], ["F"])

        with self.assertRaises(ValueError):
            anomalies_from_payload({})
        with self.assertRaises(ValueError):
            anomalies_from_payload({"items": [{"name": "X"}]})


class RegressionTest(unittest.TestCase):
    def test_fits_known_exact_relationship(self):
        # y = 3 + 2*x1 - 5*x2 exactly.
        features = [
            [0, 0], [1, 0], [0, 1], [1, 1], [2, 1],
            [3, 2], [4, 0], [2, 3], [5, 2], [1, 4],
        ]
        targets = [3 + 2 * x1 - 5 * x2 for x1, x2 in features]
        model = LinearRegression().fit(features, targets, ["x1", "x2"])
        self.assertAlmostEqual(model.intercept_, 3.0, places=5)
        self.assertAlmostEqual(model.coefficients_[0], 2.0, places=5)
        self.assertAlmostEqual(model.coefficients_[1], -5.0, places=5)
        self.assertAlmostEqual(model.predict_one([10, 2]), 13.0, places=5)
        metrics = model.metrics(features, targets)
        self.assertAlmostEqual(metrics["r2"], 1.0, places=4)
        self.assertAlmostEqual(metrics["mae"], 0.0, places=4)

    def test_predicts_noisy_data_within_tolerance(self):
        # y = 100 + 4*x with small deterministic noise.
        features = [[x] for x in range(1, 41)]
        targets = [100 + 4 * x + ((x * 7) % 5 - 2) for x in range(1, 41)]
        model = LinearRegression().fit(features, targets)
        self.assertAlmostEqual(model.predict_one([50]), 300, delta=5)
        self.assertGreater(model.metrics(features, targets)["r2"], 0.99)

    def test_fit_validation(self):
        with self.assertRaises(ValueError):
            LinearRegression().fit([[1, 2], [3, 4]], [1, 2])
        with self.assertRaises(ValueError):
            LinearRegression().fit([], [])
        with self.assertRaises(ValueError):
            regression_metrics([], [])

    def test_bundled_records_are_deterministic(self):
        first = historical_cost_records()
        second = historical_cost_records()
        self.assertEqual(first, second)
        self.assertEqual(len(first), 120)
        for record in first:
            self.assertGreater(record["total_cost"], 0)
            self.assertTrue(1 <= record["quality"] <= 5)

    def test_cost_model_holdout_quality(self):
        bundle = trained_cost_model()
        self.assertEqual(bundle["training_records"], 96)
        self.assertEqual(bundle["holdout_records"], 24)
        holdout = bundle["metrics"]["holdout"]
        self.assertGreater(holdout["r2"], 0.95)
        # Mean absolute error stays a small share of a typical cost.
        typical = sum(
            record["total_cost"] for record in historical_cost_records()
        ) / 120
        self.assertLess(holdout["mae"], 0.08 * typical)

    def test_predict_cost_shape_and_monotonicity(self):
        small = predict_cost({"area_sqft": 900, "rooms": 3, "floors": 1,
                              "bathrooms": 2, "quality": 2})
        large = predict_cost({"area_sqft": 2400, "rooms": 6, "floors": 2,
                              "bathrooms": 4, "quality": "premium"})
        self.assertGreater(large["predicted_cost"], small["predicted_cost"])
        self.assertEqual(large["currency"], "INR")
        self.assertEqual(large["inputs"]["quality"], 4.0)
        self.assertIn("area_x_quality", large["features_used"])
        self.assertIn("area_sqft", large["coefficients"])
        self.assertIn("intercept", large["coefficients"])
        self.assertAlmostEqual(
            large["predicted_cost_per_sqft"],
            large["predicted_cost"] / 2400, delta=0.02)
        self.assertGreater(large["model"]["metrics"]["holdout"]["r2"], 0.95)

        richer_finish = predict_cost(
            {"area_sqft": 1500, "quality": 5})["predicted_cost"]
        plainer_finish = predict_cost(
            {"area_sqft": 1500, "quality": 1})["predicted_cost"]
        self.assertGreater(richer_finish, plainer_finish)

    def test_predict_cost_defaults_aliases_and_validation(self):
        result = predict_cost({"area": 1200})
        self.assertEqual(result["inputs"]["area_sqft"], 1200.0)
        self.assertEqual(result["inputs"]["rooms"], 3.0)
        self.assertGreater(result["predicted_cost"], 0)
        for bad in ({}, {"area_sqft": 10}, {"area_sqft": "big"},
                    {"area_sqft": 1000, "quality": "gold"},
                    {"area_sqft": 1000, "floors": 99}):
            with self.assertRaises(ValueError):
                predict_cost(bad)


class MlApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server("127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def request(self, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_predict_cost_endpoint(self):
        status, data = self.request("/api/predict-cost", {
            "area_sqft": 1500, "rooms": 5, "floors": 2,
            "bathrooms": 3, "quality": "premium",
        })
        self.assertEqual(status, 200)
        self.assertGreater(data["predicted_cost"], 0)
        self.assertGreater(data["predicted_cost_per_sqft"], 0)
        self.assertIn("coefficients", data)
        self.assertGreater(
            data["model"]["metrics"]["holdout"]["r2"], 0.95)

    def test_predict_cost_validation(self):
        status, data = self.request("/api/predict-cost", {"rooms": 3})
        self.assertEqual(status, 400)
        self.assertIn("error", data)

    def test_anomalies_endpoint(self):
        status, data = self.request("/api/anomalies", {"items": [
            {"name": name, "metric": "room_area", "value": value,
             "unit": "m2"}
            for name, value in [
                ("Kitchen", 10), ("Bedroom", 12), ("Study", 11),
                ("Bath", 10.5), ("Hall", 11.5), ("Store", 95),
            ]
        ]})
        self.assertEqual(status, 200)
        self.assertEqual(data["anomaly_count"], 1)
        self.assertEqual(data["anomalies"][0]["name"], "Store")
        self.assertIn("reason", data["anomalies"][0])
        self.assertEqual(len(data["scored"]), 6)

        status, _ = self.request("/api/anomalies", {})
        self.assertEqual(status, 400)

    def test_audit_response_includes_anomaly_flags(self):
        plan = "\n".join([
            "Kitchen: 10x11 ft",
            "Bedroom: 12x10 ft",
            "Study: 11x10 ft",
            "Bath: 10x10 ft",
            "Hall: 12x11 ft",
            "Store: 60x50 ft",
        ])
        status, data = self.request("/api/audit", {
            "dxf_text": (BASE / "sample.dxf").read_text(),
            "plan_text": plan,
        })
        self.assertEqual(status, 200)
        self.assertIn("anomaly_flags", data)
        flagged = {flag["name"] for flag in data["anomaly_flags"]}
        self.assertIn("Store", flagged)
        # Existing audit fields are untouched.
        self.assertIn("mismatch_flags", data)
        self.assertIn("Kitchen", data["rooms"])

    def test_sample_audit_includes_anomaly_flags(self):
        status, data = self.request("/api/sample")
        self.assertEqual(status, 200)
        self.assertIn("anomaly_flags", data["audit"])


if __name__ == "__main__":
    unittest.main()
