from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import requests
from django.test import TestCase
from rest_framework.test import APIClient

from .risk import (
    classify_rain,
    classify_snow,
    classify_wind,
    evaluate_checkpoint_risk,
    summarize_and_rank_routes,
)
from .services import _weather_at_time, sample_checkpoints


class RiskClassificationTests(TestCase):
    def test_wind_thresholds_and_load_rules(self):
        self.assertEqual(classify_wind(0, 0), ("Low", False))
        self.assertEqual(classify_wind(24.9, 10000), ("Low", False))
        self.assertEqual(classify_wind(25.0, 10000), ("Moderate", False))
        self.assertEqual(classify_wind(34.9, 80000), ("Moderate", False))
        self.assertEqual(classify_wind(35.0, 40000), ("High", False))
        # >40,000 lb at 35-44 mph upgrades to Severe
        self.assertEqual(classify_wind(35.0, 40001), ("Severe", True))
        self.assertEqual(classify_wind(44.9, 80000), ("Severe", True))
        # 45-54 mph at <=30,000 lb is Severe; >30,000 lb upgrades to No Travel
        self.assertEqual(classify_wind(45.0, 30000), ("Severe", False))
        self.assertEqual(classify_wind(45.0, 30001), ("No Travel", True))
        # >=55 mph is No Travel for any load (including zero load)
        self.assertEqual(classify_wind(55.0, 0), ("No Travel", False))

    def test_rain_exact_boundaries(self):
        self.assertEqual(classify_rain(0.09), "Low")
        self.assertEqual(classify_rain(0.10), "Moderate")
        self.assertEqual(classify_rain(0.25), "Moderate")
        self.assertEqual(classify_rain(0.26), "High")
        self.assertEqual(classify_rain(0.50), "High")
        self.assertEqual(classify_rain(0.51), "Severe")
        self.assertEqual(classify_rain(1.00), "Severe")
        self.assertEqual(classify_rain(1.01), "No Travel")

    def test_snow_exact_boundaries(self):
        self.assertEqual(classify_snow(0.49), "Low")
        self.assertEqual(classify_snow(0.5), "Moderate")
        self.assertEqual(classify_snow(1.0), "Moderate")
        self.assertEqual(classify_snow(1.01), "High")
        self.assertEqual(classify_snow(2.0), "High")
        self.assertEqual(classify_snow(2.01), "Severe")
        self.assertEqual(classify_snow(3.0), "Severe")
        self.assertEqual(classify_snow(3.01), "No Travel")

    def test_combined_checkpoint_risk_never_downgrades(self):
        # Heavy rain No Travel must not be downgraded by low wind + heavy load
        res = evaluate_checkpoint_risk(
            wind_mph=10.0, rain_in_hr=1.5, snow_in_hr=0.0, load_weight_lbs=45000
        )
        self.assertEqual(res["risk_level"], "No Travel")
        self.assertEqual(res["risk_score"], 5)
        self.assertFalse(res["weather_missing"])

    def test_missing_weather_flagged_not_treated_as_safe(self):
        res = evaluate_checkpoint_risk(None, 0.0, 0.0, 20000)
        self.assertTrue(res["weather_missing"])
        self.assertEqual(res["risk_level"], "Unknown")
        self.assertEqual(res["risk_score"], 0)


class RouteRankingTests(TestCase):
    def _make_route(self, rid, duration_min, cp_specs):
        return {
            "id": rid,
            "name": rid,
            "duration_minutes": duration_min,
            "checkpoints": [
                {
                    "risk_level": lvl,
                    "risk_score": score,
                    "segment_miles": miles,
                    "weather_missing": lvl == "Unknown",
                }
                for lvl, score, miles in cp_specs
            ],
        }

    def test_recommendation_order(self):
        r1 = self._make_route("r1", 120, [("High", 3, 25), ("Low", 1, 75)])
        r2 = self._make_route("r2", 90, [("Severe", 4, 10), ("Low", 1, 90)])
        r3 = self._make_route("r3", 150, [("Moderate", 2, 50), ("Low", 1, 50)])

        ranked, reason = summarize_and_rank_routes([r1, r2, r3])
        self.assertEqual([r["id"] for r in ranked], ["r3", "r1", "r2"])
        self.assertTrue(ranked[0]["recommended"])
        self.assertFalse(ranked[1]["recommended"])
        self.assertIn("r3", reason)

    def test_recommendation_tie_breakers(self):
        a = self._make_route("a", 180, [("Moderate", 2, 50), ("Low", 1, 50)])
        b = self._make_route("b", 200, [("Low", 1, 100)])
        c = self._make_route("c", 140, [("Low", 1, 100)])
        ranked, _ = summarize_and_rank_routes([a, b, c])
        self.assertEqual([r["id"] for r in ranked], ["c", "b", "a"])

    def test_no_travel_never_recommended_as_safe(self):
        b1 = self._make_route("b1", 90, [("No Travel", 5, 5), ("Low", 1, 95)])
        b2 = self._make_route("b2", 120, [("No Travel", 5, 10), ("Low", 1, 90)])
        ranked, reason = summarize_and_rank_routes([b2, b1])
        self.assertFalse(ranked[0]["recommended"])
        self.assertFalse(ranked[1]["recommended"])
        self.assertIn("No safe route available", reason)


class CheckpointAndWeatherTests(TestCase):
    def test_sampling_intervals_10_25_50_and_eta(self):
        geom = [[40.0, -88.0], [41.0, -88.0]]  # ~69 miles
        dep = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        for interval in (10, 25, 50):
            cps = sample_checkpoints(geom, 69.0, 3600.0, dep, interval_miles=interval)
            self.assertEqual(cps[0]["mile_marker"], 0.0)
            self.assertEqual(cps[-1]["mile_marker"], 69.0)
            self.assertIn(float(interval), [cp["mile_marker"] for cp in cps])
            etas = [cp["_eta_dt"] for cp in cps]
            self.assertEqual(etas, sorted(etas))

    def test_zero_distance_checkpoint_edge_case(self):
        dep = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        cps = sample_checkpoints([[40.0, -88.0], [40.0, -88.0]], 0.0, 0.0, dep, 25)
        self.assertEqual(len(cps), 1)
        self.assertEqual(cps[0]["mile_marker"], 0.0)

    def test_weather_at_time_out_of_window(self):
        hourly = {
            "time": ["2026-12-18T00:00", "2026-12-18T01:00"],
            "wind_speed_10m": [10.0, 12.0],
            "rain": [0.0, 0.0],
            "snowfall": [0.0, 0.0],
            "temperature_2m": [5.0, 5.0],
        }
        past = datetime(2026, 12, 10, 0, 0, tzinfo=timezone.utc)
        future = datetime(2027, 1, 15, 0, 0, tzinfo=timezone.utc)
        self.assertTrue(_weather_at_time(hourly, past)["forecast_out_of_window"])
        self.assertIsNone(_weather_at_time(hourly, past)["wind_mph"])
        self.assertTrue(_weather_at_time(hourly, future)["forecast_out_of_window"])

        # Valid hour within window
        valid = _weather_at_time(hourly, datetime(2026, 12, 18, 1, 0, tzinfo=timezone.utc))
        self.assertFalse(valid["forecast_out_of_window"])
        self.assertEqual(valid["wind_mph"], 12.0)


class ApiValidationAndIntegrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_health_and_security_headers(self):
        resp = self.client.get("/api/health/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})
        self.assertEqual(resp["X-Frame-Options"], "DENY")
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")

    def test_input_validation_edge_cases(self):
        # Missing origin/destination
        self.assertEqual(
            self.client.post("/api/plan-route/", {}, format="json").status_code, 400
        )
        # Invalid interval
        self.assertEqual(
            self.client.post(
                "/api/plan-route/",
                {"origin": "A", "destination": "B", "interval_miles": 15},
                format="json",
            ).status_code,
            400,
        )
        # Negative, excessive, and non-numeric load weight
        for bad_weight in (-1, 250000, "abc"):
            resp = self.client.post(
                "/api/plan-route/",
                {"origin": "A", "destination": "B", "load_weight": bad_weight},
                format="json",
            )
            self.assertEqual(resp.status_code, 400)
        # Invalid departure_time
        self.assertEqual(
            self.client.post(
                "/api/plan-route/",
                {"origin": "A", "destination": "B", "departure_time": "not-a-date"},
                format="json",
            ).status_code,
            400,
        )
        # Identical origin and destination coordinates
        resp = self.client.post(
            "/api/plan-route/",
            {
                "origin": "A",
                "destination": "A",
                "origin_coords": {"lat": 41.88, "lon": -87.63},
                "dest_coords": {"lat": 41.88, "lon": -87.63},
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)
        # Out-of-range coordinates
        resp = self.client.post(
            "/api/plan-route/",
            {
                "origin": "A",
                "destination": "B",
                "origin_coords": {"lat": 95.0, "lon": 0.0},
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    @patch("routing.views.fetch_routes", side_effect=requests.Timeout("internal secret url"))
    def test_upstream_timeout_does_not_leak_internal_details(self, _mock):
        resp = self.client.post(
            "/api/plan-route/",
            {
                "origin": "A",
                "destination": "B",
                "origin_coords": {"lat": 41.0, "lon": -88.0},
                "dest_coords": {"lat": 42.0, "lon": -87.0},
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 502)
        self.assertNotIn("internal secret url", resp.json()["error"])

    @patch("routing.views.fetch_routes", return_value=[])
    def test_empty_routes_returns_404(self, _mock):
        resp = self.client.post(
            "/api/plan-route/",
            {
                "origin": "A",
                "destination": "B",
                "origin_coords": {"lat": 41.0, "lon": -88.0},
                "dest_coords": {"lat": 42.0, "lon": -87.0},
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 404)

    @patch("routing.services.fetch_weather_batch")
    @patch("routing.views.fetch_routes")
    def test_plan_route_end_to_end_eta_weather_and_load_rules(self, mock_routes, mock_weather):
        mock_routes.return_value = [
            {
                "id": "route-1",
                "name": "Route 1",
                "distance_miles": 50.0,
                "duration_minutes": 60.0,
                "distance_meters": 80467,
                "duration_seconds": 3600,
                "geometry": [[41.0, -88.0], [41.7, -88.0]],
            },
            {
                "id": "route-2",
                "name": "Route 2",
                "distance_miles": 55.0,
                "duration_minutes": 70.0,
                "distance_meters": 88513,
                "duration_seconds": 4200,
                "geometry": [[41.0, -88.0], [41.3, -87.5], [41.7, -88.0]],
            },
            {
                "id": "route-3",
                "name": "Route 3",
                "distance_miles": 60.0,
                "duration_minutes": 80.0,
                "distance_meters": 96560,
                "duration_seconds": 4800,
                "geometry": [[41.0, -88.0], [41.3, -88.5], [41.7, -88.0]],
            },
        ]

        base = datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc)
        hours = [(base + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(72)]

        def make_fc(wind_list):
            return {
                "hourly": {
                    "time": hours,
                    "wind_speed_10m": wind_list,
                    "rain": [0.0] * len(hours),
                    "snowfall": [0.0] * len(hours),
                    "temperature_2m": [5.0] * len(hours),
                }
            }

        # Verify checkpoint weather uses ETA (hour 1) rather than departure (hour 0):
        # Hour 0 = 10 mph (Low), Hour 1 = 48 mph (No Travel for >30k lb)
        route1_wind = [10.0, 48.0] + [10.0] * (len(hours) - 2)
        safe_wind = [15.0] * len(hours)

        def side_effect(coords, forecast_days=7):
            return [
                make_fc(route1_wind) if i < 3 else make_fc(safe_wind)
                for i in range(len(coords))
            ]

        mock_weather.side_effect = side_effect

        resp = self.client.post(
            "/api/plan-route/",
            {
                "origin": "A",
                "destination": "B",
                "origin_coords": {"lat": 41.0, "lon": -88.0},
                "dest_coords": {"lat": 41.7, "lon": -88.0},
                "departure_time": "2026-12-18T00:00:00Z",
                "load_weight": 35000,
                "interval_miles": 25,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body["routes"]), 3)
        self.assertEqual(body["routes"][0]["id"], "route-2")
        self.assertTrue(body["routes"][0]["recommended"])
        self.assertIn("recommendation_reason", body)
        self.assertEqual(body["heatmap"]["hours"], 49)
        # Route 1's destination checkpoint (ETA = 01:00Z) must reflect hour 1's 48 mph -> No Travel
        r1 = next(r for r in body["routes"] if r["id"] == "route-1")
        self.assertEqual(r1["checkpoints"][-1]["risk_level"], "No Travel")
        self.assertTrue(r1["checkpoints"][-1]["load_adjusted"])
