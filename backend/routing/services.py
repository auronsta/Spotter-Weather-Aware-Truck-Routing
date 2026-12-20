"""External API integrations (geocoding, OSRM routing, Open-Meteo weather) and corridor sampling."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .risk import evaluate_checkpoint_risk

logger = logging.getLogger(__name__)

USER_AGENT = "SpotterWeatherRouting/1.0 (assessment)"
METERS_PER_MILE = 1609.344
EARTH_RADIUS_MILES = 3958.7613


def _build_http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=2,
        backoff_factor=0.3,
        status_forcelist=[429, 502, 503, 504],
        allowed_methods=["GET"],
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": USER_AGENT})
    return session


_HTTP = _build_http_session()


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in miles between two (lat, lon) points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_MILES * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def autocomplete_place(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """Return place suggestions using Photon (OpenStreetMap) API."""
    if not query or len(query.strip()) < 2:
        return []
    resp = _HTTP.get(
        "https://photon.komoot.io/api/",
        params={"q": query.strip(), "limit": limit},
        timeout=8,
    )
    resp.raise_for_status()
    features = resp.json().get("features", [])
    results = []
    for feat in features:
        props = feat.get("properties", {})
        lon, lat = feat["geometry"]["coordinates"]
        parts = [
            props.get("name"),
            props.get("city"),
            props.get("state"),
            props.get("country"),
        ]
        label = ", ".join(dict.fromkeys(p for p in parts if p))
        if label:
            results.append({"label": label, "lat": lat, "lon": lon})
    return results


def geocode_place(query: str) -> dict[str, Any]:
    """Resolve a place name or 'lat, lon' string into {label, lat, lon}."""
    raw = query.strip()
    if "," in raw:
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) == 2:
            try:
                lat, lon = float(parts[0]), float(parts[1])
                if -90 <= lat <= 90 and -180 <= lon <= 180:
                    return {"label": raw, "lat": lat, "lon": lon}
            except ValueError:
                pass

    resp = _HTTP.get(
        "https://nominatim.openstreetmap.org/search",
        params={"q": raw, "format": "json", "limit": 1},
        timeout=10,
    )
    resp.raise_for_status()
    data = resp.json()
    if data:
        return {
            "label": data[0].get("display_name", raw),
            "lat": float(data[0]["lat"]),
            "lon": float(data[0]["lon"]),
        }

    # Fallback to Photon if Nominatim returns nothing
    suggestions = autocomplete_place(raw, limit=1)
    if suggestions:
        return suggestions[0]
    raise ValueError(f"Could not geocode location: '{query}'")


def _osrm_request(coords: list[tuple[float, float]], alternatives: int = 3) -> list[dict]:
    """Call OSRM route API for a sequence of (lat, lon) waypoints."""
    coord_str = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in coords)
    url = f"https://router.project-osrm.org/route/v1/driving/{coord_str}"
    resp = _HTTP.get(
        url,
        params={
            "alternatives": alternatives if len(coords) == 2 else "false",
            "overview": "full",
            "geometries": "geojson",
            "steps": "false",
        },
        timeout=15,
    )
    resp.raise_for_status()
    payload = resp.json()
    if payload.get("code") != "Ok":
        return []
    return payload.get("routes", [])


def fetch_routes(
    origin: tuple[float, float], dest: tuple[float, float]
) -> list[dict[str, Any]]:
    """Fetch up to 3 distinct driving routes between origin and destination."""
    raw_routes = _osrm_request([origin, dest], alternatives=3)

    # If OSRM returns fewer than 3 routes, generate via-waypoint alternatives
    # perpendicular to the origin->dest vector so the driver gets 3 options.
    if len(raw_routes) < 3:
        mid_lat = (origin[0] + dest[0]) / 2
        mid_lon = (origin[1] + dest[1]) / 2
        dlat = dest[0] - origin[0]
        dlon = dest[1] - origin[1]
        span = math.hypot(dlat, dlon) or 0.1
        # Perpendicular unit vector scaled by ~12% of trip span (clamped)
        offset = max(0.05, min(1.5, span * 0.14))
        perp_lat = -dlon / span * offset
        perp_lon = dlat / span * offset

        for sign in (1, -1):
            if len(raw_routes) >= 3:
                break
            via = (mid_lat + sign * perp_lat, mid_lon + sign * perp_lon)
            try:
                alt = _osrm_request([origin, via, dest], alternatives=1)
                for candidate in alt:
                    cand_coords = candidate["geometry"]["coordinates"]
                    cand_mid = cand_coords[len(cand_coords) // 2]
                    is_distinct = all(
                        abs(candidate["distance"] - r["distance"])
                        / max(r["distance"], 1)
                        > 0.02
                        or haversine_miles(
                            cand_mid[1],
                            cand_mid[0],
                            r["geometry"]["coordinates"][
                                len(r["geometry"]["coordinates"]) // 2
                            ][1],
                            r["geometry"]["coordinates"][
                                len(r["geometry"]["coordinates"]) // 2
                            ][0],
                        )
                        > 10.0
                        for r in raw_routes
                    )
                    if is_distinct:
                        raw_routes.append(candidate)
                        break
            except requests.RequestException:
                continue

    routes = []
    for idx, r in enumerate(raw_routes[:3]):
        coords = r["geometry"]["coordinates"]  # [lon, lat]
        dist_miles = r["distance"] / METERS_PER_MILE
        dur_minutes = r["duration"] / 60.0
        routes.append(
            {
                "id": f"route-{idx + 1}",
                "name": f"Route {idx + 1}",
                "distance_miles": round(dist_miles, 1),
                "duration_minutes": round(dur_minutes, 1),
                "distance_meters": r["distance"],
                "duration_seconds": r["duration"],
                "geometry": [[c[1], c[0]] for c in coords],  # [lat, lon] for Leaflet
            }
        )
    return routes


def sample_checkpoints(
    geometry_latlon: list[list[float]],
    total_distance_miles: float,
    total_duration_seconds: float,
    departure_dt: datetime,
    interval_miles: int,
) -> list[dict[str, Any]]:
    """Sample checkpoints along a [lat, lon] polyline every `interval_miles` miles."""
    if not geometry_latlon:
        return []

    checkpoints: list[dict[str, Any]] = []
    cum_miles = 0.0
    next_target = 0.0

    def add_point(lat: float, lon: float, mile_mark: float) -> None:
        frac = min(1.0, mile_mark / total_distance_miles) if total_distance_miles > 0 else 0.0
        eta = departure_dt + timedelta(seconds=frac * total_duration_seconds)
        checkpoints.append(
            {
                "index": len(checkpoints),
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "mile_marker": round(mile_mark, 1),
                "eta": eta.isoformat(),
                "_eta_dt": eta,
            }
        )

    add_point(geometry_latlon[0][0], geometry_latlon[0][1], 0.0)
    next_target = float(interval_miles)

    for i in range(1, len(geometry_latlon)):
        lat1, lon1 = geometry_latlon[i - 1]
        lat2, lon2 = geometry_latlon[i]
        seg_miles = haversine_miles(lat1, lon1, lat2, lon2)
        if seg_miles <= 0:
            continue

        while cum_miles + seg_miles >= next_target and next_target < total_distance_miles:
            ratio = (next_target - cum_miles) / seg_miles
            ilat = lat1 + ratio * (lat2 - lat1)
            ilon = lon1 + ratio * (lon2 - lon1)
            add_point(ilat, ilon, next_target)
            next_target += interval_miles

        cum_miles += seg_miles

    # Always include destination checkpoint if meaningfully past the last sample
    if not checkpoints or (total_distance_miles - checkpoints[-1]["mile_marker"]) > 0.5:
        end_lat, end_lon = geometry_latlon[-1]
        add_point(end_lat, end_lon, total_distance_miles)

    # Assign segment miles represented by each checkpoint (midpoint Voronoi intervals)
    for idx, cp in enumerate(checkpoints):
        prev_m = checkpoints[idx - 1]["mile_marker"] if idx > 0 else 0.0
        next_m = (
            checkpoints[idx + 1]["mile_marker"]
            if idx + 1 < len(checkpoints)
            else total_distance_miles
        )
        left = (cp["mile_marker"] - prev_m) / 2.0 if idx > 0 else 0.0
        right = (
            (next_m - cp["mile_marker"]) / 2.0
            if idx + 1 < len(checkpoints)
            else 0.0
        )
        cp["segment_miles"] = round(left + right, 2)

    return checkpoints


def fetch_weather_batch(
    points: list[tuple[float, float]], forecast_days: int = 7
) -> list[dict[str, Any]]:
    """Fetch hourly weather forecasts for a list of (lat, lon) points via Open-Meteo."""
    if not points:
        return []

    results: list[dict[str, Any]] = []
    chunk_size = 50
    for start in range(0, len(points), chunk_size):
        chunk = points[start : start + chunk_size]
        lats = ",".join(f"{p[0]:.4f}" for p in chunk)
        lons = ",".join(f"{p[1]:.4f}" for p in chunk)
        resp = _HTTP.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lats,
                "longitude": lons,
                "hourly": "wind_speed_10m,rain,snowfall,temperature_2m",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "forecast_days": forecast_days,
                "timezone": "UTC",
            },
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()
        chunk_list = data if isinstance(data, list) else [data]
        results.extend(chunk_list)
    return results


def _weather_at_time(
    hourly: dict[str, list], target_dt: datetime
) -> dict[str, Any]:
    """Extract nearest-hour weather values from an Open-Meteo hourly block.

    Flags missing or out-of-window forecasts rather than defaulting to safe weather.
    """
    times = hourly.get("time", [])
    if not times:
        return {
            "wind_mph": None,
            "rain_in": None,
            "snow_in": None,
            "temp_c": None,
            "forecast_out_of_window": True,
        }

    target_utc = target_dt.astimezone(timezone.utc)
    first_dt = datetime.fromisoformat(times[0]).replace(tzinfo=timezone.utc)
    last_dt = datetime.fromisoformat(times[-1]).replace(tzinfo=timezone.utc)

    # Allow 1h rounding margin at the edges of the forecast horizon
    if target_utc < first_dt - timedelta(hours=1) or target_utc > last_dt + timedelta(hours=1):
        return {
            "wind_mph": None,
            "rain_in": None,
            "snow_in": None,
            "temp_c": None,
            "forecast_out_of_window": True,
        }

    idx = round((target_utc - first_dt).total_seconds() / 3600.0)
    idx = max(0, min(len(times) - 1, idx))

    wind_raw = (hourly.get("wind_speed_10m") or [None] * len(times))[idx]
    rain_raw = (hourly.get("rain") or [None] * len(times))[idx]
    snow_raw = (hourly.get("snowfall") or [None] * len(times))[idx]
    temp_raw = (hourly.get("temperature_2m") or [None] * len(times))[idx]

    return {
        "wind_mph": round(float(wind_raw), 1) if wind_raw is not None else None,
        "rain_in": round(float(rain_raw), 2) if rain_raw is not None else None,
        "snow_in": round(float(snow_raw), 2) if snow_raw is not None else None,
        "temp_c": round(float(temp_raw), 1) if temp_raw is not None else None,
        "forecast_out_of_window": False,
    }


def enrich_routes_and_heatmap(
    routes: list[dict[str, Any]],
    departure_dt: datetime,
    load_weight_lbs: float,
    interval_miles: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Sample checkpoints, fetch weather in one batch, score risk, and build 0-48h heatmap."""
    # 1. Sample checkpoints for each route
    all_cp_coords: list[tuple[float, float]] = []
    for route in routes:
        cps = sample_checkpoints(
            route["geometry"],
            route["distance_miles"],
            route["duration_seconds"],
            departure_dt,
            interval_miles,
        )
        route["checkpoints"] = cps
        for cp in cps:
            all_cp_coords.append((cp["lat"], cp["lon"]))

    # 2. Sample ~30 corridor points across all routes for the 0-48h heatmap
    corridor_coords: list[tuple[float, float]] = []
    for route in routes:
        geom = route["geometry"]
        step = max(1, len(geom) // 14)
        for pt in geom[::step]:
            lat, lon = round(pt[0], 4), round(pt[1], 4)
            if all(haversine_miles(lat, lon, clat, clon) > 8.0 for clat, clon in corridor_coords):
                corridor_coords.append((lat, lon))

    # 3. Single batched Open-Meteo fetch for both checkpoints and corridor points
    combined_coords = all_cp_coords + corridor_coords
    now_utc = datetime.now(timezone.utc)
    hours_from_now = max(
        0.0, (departure_dt.astimezone(timezone.utc) - now_utc).total_seconds() / 3600.0
    )
    max_eta_hours = max(
        (r["duration_seconds"] / 3600.0 for r in routes), default=48.0
    )
    days_ahead = max(3, min(16, int((hours_from_now + max_eta_hours + 48) // 24) + 2))
    forecasts = fetch_weather_batch(combined_coords, forecast_days=days_ahead)
    if len(forecasts) != len(combined_coords):
        raise requests.RequestException(
            f"Weather API returned {len(forecasts)} records for {len(combined_coords)} coordinates."
        )

    cp_forecasts = forecasts[: len(all_cp_coords)]
    corridor_forecasts = forecasts[len(all_cp_coords) :]

    # 4. Evaluate each checkpoint at its ETA
    cursor = 0
    for route in routes:
        for cp in route["checkpoints"]:
            hourly = cp_forecasts[cursor].get("hourly", {})
            cursor += 1
            eta_dt = cp.pop("_eta_dt")
            wx = _weather_at_time(hourly, eta_dt)
            risk = evaluate_checkpoint_risk(
                wx["wind_mph"], wx["rain_in"], wx["snow_in"], load_weight_lbs
            )
            cp.update(wx)
            cp.update(risk)

    # 5. Build 0-48 hour corridor heatmap frames
    heatmap_points = []
    for (lat, lon), fc in zip(corridor_coords, corridor_forecasts):
        hourly = fc.get("hourly", {})
        frames = []
        for h in range(49):
            t = departure_dt + timedelta(hours=h)
            wx = _weather_at_time(hourly, t)
            risk = evaluate_checkpoint_risk(
                wx["wind_mph"], wx["rain_in"], wx["snow_in"], load_weight_lbs
            )
            frames.append(
                {
                    "risk_score": risk["risk_score"],
                    "risk_level": risk["risk_level"],
                    "wind_mph": wx["wind_mph"],
                    "rain_in": wx["rain_in"],
                    "snow_in": wx["snow_in"],
                }
            )
        heatmap_points.append({"lat": lat, "lon": lon, "hourly": frames})

    heatmap = {
        "hours": 49,
        "start_time": departure_dt.isoformat(),
        "points": heatmap_points,
    }
    return routes, heatmap
