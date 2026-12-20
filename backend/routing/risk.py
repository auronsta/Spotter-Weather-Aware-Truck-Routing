"""Weather risk classification, load-weight adjustments, and route ranking."""

from __future__ import annotations

RISK_LEVELS = ("Low", "Moderate", "High", "Severe", "No Travel")
RISK_SCORES = {level: idx + 1 for idx, level in enumerate(RISK_LEVELS)}


def classify_wind(wind_mph: float, load_weight_lbs: float = 0.0) -> tuple[str, bool]:
    """Return (risk_level, load_adjusted) for wind speed and truck load weight.

    Thresholds:
      <25 mph: Low
      25-34 mph: Moderate
      35-44 mph: High (>40,000 lb -> Severe)
      45-54 mph: Severe (>30,000 lb -> No Travel)
      >=55 mph: No Travel (any load)
    """
    if wind_mph >= 55:
        return "No Travel", False
    if 45 <= wind_mph < 55:
        if load_weight_lbs > 30000:
            return "No Travel", True
        return "Severe", False
    if 35 <= wind_mph < 45:
        if load_weight_lbs > 40000:
            return "Severe", True
        return "High", False
    if 25 <= wind_mph < 35:
        return "Moderate", False
    return "Low", False


def classify_rain(rain_in_hr: float) -> str:
    """Return risk level for rain intensity (in/hr).

    Thresholds:
      <0.10: Low | 0.10-0.25: Moderate | >0.25-0.50: High | >0.50-1.00: Severe | >1.00: No Travel
    """
    if rain_in_hr > 1.00:
        return "No Travel"
    if rain_in_hr > 0.50:
        return "Severe"
    if rain_in_hr > 0.25:
        return "High"
    if rain_in_hr >= 0.10:
        return "Moderate"
    return "Low"


def classify_snow(snow_in_hr: float) -> str:
    """Return risk level for snow intensity (in/hr).

    Thresholds:
      <0.5: Low | 0.5-1.0: Moderate | >1.0-2.0: High | >2.0-3.0: Severe | >3.0: No Travel
    """
    if snow_in_hr > 3.0:
        return "No Travel"
    if snow_in_hr > 2.0:
        return "Severe"
    if snow_in_hr > 1.0:
        return "High"
    if snow_in_hr >= 0.5:
        return "Moderate"
    return "Low"


def evaluate_checkpoint_risk(
    wind_mph: float | None,
    rain_in_hr: float | None,
    snow_in_hr: float | None,
    load_weight_lbs: float = 0.0,
) -> dict:
    """Evaluate overall checkpoint weather risk combining wind (with load rules), rain, and snow.

    Missing weather metrics are flagged explicitly rather than treated as safe.
    """
    if wind_mph is None or rain_in_hr is None or snow_in_hr is None:
        return {
            "risk_level": "Unknown",
            "risk_score": 0,
            "load_adjusted": False,
            "weather_missing": True,
            "factors": {
                "wind": "Unknown" if wind_mph is None else classify_wind(wind_mph, load_weight_lbs)[0],
                "rain": "Unknown" if rain_in_hr is None else classify_rain(rain_in_hr),
                "snow": "Unknown" if snow_in_hr is None else classify_snow(snow_in_hr),
            },
        }

    wind_level, load_adjusted = classify_wind(wind_mph, load_weight_lbs)
    rain_level = classify_rain(rain_in_hr)
    snow_level = classify_snow(snow_in_hr)

    candidates = [wind_level, rain_level, snow_level]
    overall_level = max(candidates, key=lambda lvl: RISK_SCORES[lvl])
    return {
        "risk_level": overall_level,
        "risk_score": RISK_SCORES[overall_level],
        "load_adjusted": load_adjusted,
        "weather_missing": False,
        "factors": {
            "wind": wind_level,
            "rain": rain_level,
            "snow": snow_level,
        },
    }


def _build_recommendation_reason(best: dict, ranked: list[dict]) -> str:
    """Return a plain-English explanation for the route recommendation."""
    s = best["summary"]
    if s["has_no_travel"]:
        return (
            "No safe route available: all route options contain No Travel weather "
            "conditions. Delay departure or adjust cargo load."
        )

    parts = [
        f"{s['severe_miles']} Severe mi",
        f"{s['high_miles']} High mi",
        f"avg risk {s['avg_risk']}",
        f"{round(best['duration_minutes'])} min travel time",
    ]
    if s["missing_weather_checkpoints"] > 0:
        parts.append(
            f"{s['missing_weather_checkpoints']} checkpoint(s) missing forecast data"
        )
    return f"{best['name']} selected by safety priority: " + ", ".join(parts) + "."


def summarize_and_rank_routes(routes: list[dict]) -> tuple[list[dict], str]:
    """Compute risk mileage summaries and sort routes by safety then travel time.

    Lexicographical preference order:
      1. No Travel guard (routes with No Travel miles never outrank passable routes)
      2. Fewest Severe miles
      3. Fewest High miles
      4. Lowest average risk score
      5. Shortest travel time (duration_minutes)
    """
    for route in routes:
        checkpoints = route.get("checkpoints", [])
        miles_by_level = {lvl: 0.0 for lvl in RISK_LEVELS}
        weighted_risk_sum = 0.0
        scored_seg_miles = 0.0
        missing_count = 0

        for cp in checkpoints:
            seg = float(cp.get("segment_miles", 0.0))
            lvl = cp["risk_level"]
            if lvl == "Unknown" or cp.get("weather_missing"):
                missing_count += 1
                continue
            miles_by_level[lvl] += seg
            weighted_risk_sum += cp["risk_score"] * seg
            scored_seg_miles += seg

        scored_cps = [cp for cp in checkpoints if not cp.get("weather_missing")]
        avg_risk = (
            round(weighted_risk_sum / scored_seg_miles, 2)
            if scored_seg_miles > 0
            else (
                round(
                    sum(cp["risk_score"] for cp in scored_cps) / len(scored_cps), 2
                )
                if scored_cps
                else 0.0
            )
        )

        route["summary"] = {
            "no_travel_miles": round(miles_by_level["No Travel"], 1),
            "severe_miles": round(miles_by_level["Severe"], 1),
            "high_miles": round(miles_by_level["High"], 1),
            "moderate_miles": round(miles_by_level["Moderate"], 1),
            "low_miles": round(miles_by_level["Low"], 1),
            "avg_risk": avg_risk,
            "has_no_travel": miles_by_level["No Travel"] > 0,
            "missing_weather_checkpoints": missing_count,
        }
        route["recommended"] = False

    ranked = sorted(
        routes,
        key=lambda r: (
            1 if r["summary"]["has_no_travel"] else 0,
            r["summary"]["no_travel_miles"],
            r["summary"]["severe_miles"],
            r["summary"]["high_miles"],
            r["summary"]["avg_risk"],
            r["duration_minutes"],
        ),
    )

    reason = ""
    if ranked:
        if not ranked[0]["summary"]["has_no_travel"]:
            ranked[0]["recommended"] = True
        for idx, route in enumerate(ranked):
            route["rank"] = idx + 1
        reason = _build_recommendation_reason(ranked[0], ranked)

    return ranked, reason
