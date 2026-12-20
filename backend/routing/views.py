"""REST API views for weather-aware truck routing."""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone

import requests
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .risk import summarize_and_rank_routes
from .services import (
    autocomplete_place,
    enrich_routes_and_heatmap,
    fetch_routes,
    geocode_place,
    haversine_miles,
)

logger = logging.getLogger(__name__)


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode_suggest(request):
    q = (request.query_params.get("q") or "").strip()[:200]
    try:
        return Response({"results": autocomplete_place(q)})
    except requests.RequestException as exc:
        logger.warning("Autocomplete failed: %s", exc)
        return Response(
            {"error": "Geocoding service is temporarily unavailable."},
            status=status.HTTP_502_BAD_GATEWAY,
        )


def _parse_coords(raw, label: str):
    if not isinstance(raw, dict) or "lat" not in raw or "lon" not in raw:
        return None
    lat = float(raw["lat"])
    lon = float(raw["lon"])
    if not (math.isfinite(lat) and math.isfinite(lon)):
        raise ValueError("Coordinates must be finite numbers.")
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Coordinates out of valid range.")
    return {"label": label, "lat": lat, "lon": lon}


@api_view(["POST"])
def plan_route(request):
    data = request.data
    origin_text = str(data.get("origin") or "").strip()[:200]
    dest_text = str(data.get("destination") or "").strip()[:200]
    if not origin_text or not dest_text:
        return Response(
            {"error": "Both origin and destination are required."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        load_weight = float(data.get("load_weight", 0))
        if not math.isfinite(load_weight) or load_weight < 0 or load_weight > 200000:
            raise ValueError
    except (TypeError, ValueError):
        return Response(
            {"error": "load_weight must be between 0 and 200,000 lbs."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        interval_miles = int(data.get("interval_miles", 25))
        if interval_miles not in (10, 25, 50):
            raise ValueError
    except (TypeError, ValueError):
        return Response(
            {"error": "interval_miles must be 10, 25, or 50."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    dep_raw = data.get("departure_time")
    if dep_raw:
        try:
            departure_dt = datetime.fromisoformat(str(dep_raw).replace("Z", "+00:00"))
            if departure_dt.tzinfo is None:
                departure_dt = departure_dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return Response(
                {"error": "departure_time must be a valid ISO-8601 datetime."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    else:
        departure_dt = datetime.now(timezone.utc)

    try:
        origin_geo = _parse_coords(data.get("origin_coords"), origin_text) or geocode_place(
            origin_text
        )
        dest_geo = _parse_coords(data.get("dest_coords"), dest_text) or geocode_place(
            dest_text
        )
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except requests.RequestException as exc:
        logger.warning("Geocoding failed: %s", exc)
        return Response(
            {"error": "Geocoding service is temporarily unavailable."},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    if (
        haversine_miles(
            origin_geo["lat"], origin_geo["lon"], dest_geo["lat"], dest_geo["lon"]
        )
        < 0.5
    ):
        return Response(
            {"error": "Origin and destination must be at least 0.5 miles apart."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        routes = fetch_routes(
            (origin_geo["lat"], origin_geo["lon"]),
            (dest_geo["lat"], dest_geo["lon"]),
        )
        if not routes:
            return Response(
                {"error": "No driving routes found between these locations."},
                status=status.HTTP_404_NOT_FOUND,
            )
        routes, heatmap = enrich_routes_and_heatmap(
            routes, departure_dt, load_weight, interval_miles
        )
        ranked_routes, recommendation_reason = summarize_and_rank_routes(routes)
    except requests.RequestException as exc:
        logger.warning("Routing/weather upstream failure: %s", exc)
        return Response(
            {"error": "Upstream routing or weather service is temporarily unavailable. Please retry."},
            status=status.HTTP_502_BAD_GATEWAY,
        )

    return Response(
        {
            "origin": origin_geo,
            "destination": dest_geo,
            "departure_time": departure_dt.isoformat(),
            "load_weight": load_weight,
            "interval_miles": interval_miles,
            "recommendation_reason": recommendation_reason,
            "routes": ranked_routes,
            "heatmap": heatmap,
        }
    )
