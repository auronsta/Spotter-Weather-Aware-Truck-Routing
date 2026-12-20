# Spotter — Weather-Aware Truck Routing

Full-stack **React + Django** application that helps truck drivers choose the safest route by evaluating **ETA-based weather forecasts, cargo load weight, and travel time** across up to 3 driving routes.

## Table of Contents

- [Demo Video](#demo-video)
- [Features](#features)
- [Architecture](#architecture)
- [Request & Data Flow](#request--data-flow)
- [Weather Risk Rules & Ranking](#weather-risk-rules--ranking)
- [Project Structure](#project-structure)
- [Tech Stack & External Services](#tech-stack--external-services)
- [Local Development](#local-development)
- [Testing & Linting](#testing--linting)
- [API Reference](#api-reference)
- [Environment Variables & Deployment](#environment-variables--deployment)

## Demo Video

▶️ **[Watch the full project walkthrough (`spotter-demo.mp4`, 3m 28s)](./spotter-demo.mp4)**

Narrated by **Anurag Kumar Singh** (AI Engineer & Open Source Developer), covering:
- **Introduction & Architecture** — React 19 + Vite + Leaflet/Canvas frontend, Django REST API, Photon, Nominatim, OSRM, and Open-Meteo integration
- **Live Walkthrough** — Trip inputs, sampling intervals (`10 / 25 / 50 mi`), fetching 3 live routes with ETA-based weather, and comparing ranked options
- **Safety Engine** — Wind, rain, and snow thresholds, load-weight wind escalations, and safety-first ranking logic
- **Checkpoints & 0–48h Heatmap** — Per-mile weather breakdown, missing-forecast flagging, and interactive corridor forecast timeline

## Features

- **3 Route Options**: Queries OSRM driving routes (with automatic perpendicular via-waypoint fallback if OSRM returns fewer than 3 alternatives).
- **Place Autocomplete & Geocoding**: Uses Photon (OpenStreetMap) for live suggestions and Nominatim for forward geocoding (with Photon fallback and direct `lat, lon` parsing).
- **ETA-Based Checkpoint Weather**: Samples each route every **10, 25, or 50 miles** (Voronoi midpoint segment weighting) and fetches **Open-Meteo** hourly forecasts at each checkpoint's estimated arrival time (ETA).
- **Single-Batch Weather Fetching**: Combines route checkpoints and corridor heatmap points into batched Open-Meteo requests (50 coordinates per call) with retry/backoff and explicit flagging for missing or out-of-window forecasts.
- **Load-Weight Safety Rules**: Escalates high-wind risk based on cargo weight (up to 200,000 lbs).
- **Safety-First Route Ranking**: Sorts routes lexicographically by safety metrics before travel time, with a hard guard against **No Travel** segments.
- **Interactive Map & 0–48h Corridor Heatmap**: Leaflet map with color-coded checkpoints, ETAs, weather popups, and a custom HTML5 Canvas heatmap layer with a **0–48 hour forecast slider** and play/pause controls.

## Architecture

```mermaid
flowchart LR
    User["Driver / Browser"] --> UI["React + Vite Frontend\n(Leaflet + Canvas Heatmap)"]
    UI -->|"/api/* (Vite proxy in dev)"| API["Django REST API\n(views.py, throttled 120/min)"]

    API --> Risk["Risk & Ranking Engine\n(risk.py)"]
    API --> Svc["Service Layer\n(services.py)"]

    Svc --> Photon["Photon API\n(Autocomplete)"]
    Svc --> Nominatim["Nominatim API\n(Geocoding)"]
    Svc --> OSRM["OSRM Public API\n(Driving Routes)"]
    Svc --> Meteo["Open-Meteo API\n(Hourly Forecasts)"]
```

## Request & Data Flow

```mermaid
sequenceDiagram
    actor Driver
    participant FE as React Frontend
    participant BE as Django API
    participant GEO as Photon / Nominatim
    participant OSRM as OSRM Routing
    participant WX as Open-Meteo

    Driver->>FE: Type origin / destination
    FE->>BE: GET /api/geocode/?q=...
    BE->>GEO: Query Photon autocomplete
    GEO-->>BE: Place suggestions
    BE-->>FE: { results: [...] }

    Driver->>FE: Set departure time, load weight, interval & submit
    FE->>BE: POST /api/plan-route/
    BE->>BE: Validate inputs (weight, interval, ISO-8601 time, coords)
    opt Coordinates not provided
        BE->>GEO: Geocode via Nominatim (Photon fallback)
        GEO-->>BE: { label, lat, lon }
    end
    BE->>OSRM: Request up to 3 driving routes
    OSRM-->>BE: Route geometries, distance & duration
    BE->>BE: Sample checkpoints (10/25/50 mi) + ~30 corridor points
    BE->>WX: Batched hourly forecast request (chunks of 50)
    WX-->>BE: wind_speed_10m, rain, snowfall, temperature_2m
    BE->>BE: Evaluate checkpoint risk at ETA + 0-48h heatmap frames
    BE->>BE: Summarize mileage & rank routes by safety priority
    BE-->>FE: Ranked routes, recommendation_reason & heatmap
    FE-->>Driver: Render routes, checkpoints & animated heatmap
```

## Weather Risk Rules & Ranking

### Per-Metric Thresholds

Each checkpoint takes the **worst** (highest score) of wind, rain, and snow risk. Missing or out-of-window forecast values are marked `Unknown` (`risk_score: 0`, `weather_missing: true`) rather than treated as safe.

| Risk Level | Score | Wind (`mph`) | Rain (`in/hr`) | Snow (`in/hr`) |
| :--- | :---: | :--- | :--- | :--- |
| **Low** | 1 | `< 25` | `< 0.10` | `< 0.5` |
| **Moderate** | 2 | `25 – 34` | `0.10 – 0.25` | `0.5 – 1.0` |
| **High** | 3 | `35 – 44` | `> 0.25 – 0.50` | `> 1.0 – 2.0` |
| **Severe** | 4 | `45 – 54` | `> 0.50 – 1.00` | `> 2.0 – 3.0` |
| **No Travel** | 5 | `≥ 55` | `> 1.00` | `> 3.0` |

### Load-Weight Wind Escalations

| Wind Speed | Load Weight | Effective Risk |
| :--- | :--- | :--- |
| `≥ 55 mph` | Any load | **No Travel** |
| `45 – 54 mph` | `> 30,000 lb` | **No Travel** *(load adjusted)* |
| `35 – 44 mph` | `> 40,000 lb` | **Severe** *(load adjusted)* |

### Route Ranking Priority

```mermaid
flowchart TD
    A["Candidate Routes (up to 3)"] --> B["1. No Travel Guard\n(0 No Travel mi before any >0)"]
    B --> C["2. Fewest No Travel miles"]
    C --> D["3. Fewest Severe miles"]
    D --> E["4. Fewest High miles"]
    E --> F["5. Lowest segment-weighted\navg_risk score"]
    F --> G["6. Shortest travel time\n(duration_minutes)"]
    G --> H{"Top route has\nNo Travel miles?"}
    H -->|No| I["Mark rank #1 as\nrecommended: true"]
    H -->|Yes| J["Do not recommend;\nadvise delaying or reducing load"]
```

## Project Structure

```text
spotter-weather-routing/
├── backend/
│   ├── config/
│   │   ├── settings.py      # Env-driven Django, CORS, security & DRF throttle config
│   │   └── urls.py          # Mounts /admin/ and /api/
│   ├── routing/
│   │   ├── risk.py          # Risk thresholds, load rules, summaries & route ranking
│   │   ├── services.py      # Photon, Nominatim, OSRM, Open-Meteo batching & heatmap
│   │   ├── urls.py          # /health/, /geocode/, /plan-route/
│   │   ├── views.py         # DRF views & input validation
│   │   └── tests.py         # Unit & API validation tests
│   ├── manage.py
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── components/
    │   │   ├── ErrorBoundary.jsx
    │   │   ├── LocationInput.jsx
    │   │   └── RouteMap.jsx # Leaflet map + HTML5 Canvas 0–48h heatmap
    │   ├── api.js
    │   ├── constants.js
    │   ├── App.jsx
    │   ├── App.css
    │   └── App.test.jsx
    ├── package.json
    └── vite.config.js       # /api proxy to http://127.0.0.1:8000
```

## Tech Stack & External Services

| Layer | Technologies |
| :--- | :--- |
| **Frontend** | React 19, Vite 8, Leaflet, `lucide-react`, Vitest + Testing Library, `oxlint` |
| **Backend** | Django 6.1, Django REST Framework 3.18, `django-cors-headers`, `requests` (with retries), SQLite |
| **External APIs** | [Photon](https://photon.komoot.io/) (autocomplete), [Nominatim](https://nominatim.openstreetmap.org/) (geocoding), [OSRM](https://router.project-osrm.org/) (driving routes), [Open-Meteo](https://open-meteo.com/) (hourly weather forecasts) |

## Local Development

### 1. Backend (Django)

```bash
cd backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python manage.py runserver 8000
```

*(If `backend/venv` already exists, just run `source venv/bin/activate && python manage.py runserver 8000`.)*

### 2. Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. In development, Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

## Testing & Linting

```bash
# Backend tests
cd backend
source venv/bin/activate
python manage.py test routing

# Frontend tests, lint & production build
cd frontend
npm test
npm run lint
npm run build
```

## API Reference

All endpoints are throttled at **120 requests/minute** per anonymous client via DRF's `AnonRateThrottle`.

### `GET /api/health/`

Simple liveness check.

```json
{ "status": "ok" }
```

### `GET /api/geocode/?q=<query>`

Returns up to 5 place autocomplete suggestions from Photon. Queries shorter than 2 characters return an empty list. Input is trimmed to 200 characters.

```json
{
  "results": [
    { "label": "Chicago, Illinois, United States", "lat": 41.8755, "lon": -87.6244 }
  ]
}
```

### `POST /api/plan-route/`

Computes up to 3 driving routes, scores weather risk at each checkpoint's ETA, ranks routes by safety, and returns 49 hourly frames (`0–48h`) for the corridor heatmap.

**Request Body**

```json
{
  "origin": "Chicago, IL",
  "destination": "Denver, CO",
  "origin_coords": { "lat": 41.8781, "lon": -87.6298 },
  "dest_coords": { "lat": 39.7392, "lon": -104.9903 },
  "departure_time": "2026-12-20T08:00:00Z",
  "load_weight": 42000,
  "interval_miles": 25
}
```

| Field | Required | Validation |
| :--- | :---: | :--- |
| `origin` / `destination` | Yes | Non-empty strings (max 200 chars); must resolve ≥ 0.5 miles apart |
| `origin_coords` / `dest_coords` | No | Optional `{ lat, lon }`; finite numbers within `[-90, 90]` / `[-180, 180]` (skips geocoding) |
| `departure_time` | No | ISO-8601 datetime (defaults to current UTC time; naive timestamps treated as UTC) |
| `load_weight` | No | `0` to `200,000` lbs (default `0`) |
| `interval_miles` | No | `10`, `25`, or `50` (default `25`) |

**Response Shape (abbreviated)**

```json
{
  "origin": { "label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298 },
  "destination": { "label": "Denver, CO", "lat": 39.7392, "lon": -104.9903 },
  "departure_time": "2026-12-20T08:00:00+00:00",
  "load_weight": 42000,
  "interval_miles": 25,
  "recommendation_reason": "Route 1 selected by safety priority: 0.0 Severe mi, 0.0 High mi, avg risk 1.0, 882 min travel time.",
  "routes": [
    {
      "rank": 1,
      "recommended": true,
      "duration_minutes": 882.0,
      "distance_miles": 1004.2,
      "summary": {
        "no_travel_miles": 0.0,
        "severe_miles": 0.0,
        "high_miles": 0.0,
        "moderate_miles": 50.0,
        "low_miles": 954.2,
        "avg_risk": 1.05,
        "has_no_travel": false,
        "missing_weather_checkpoints": 0
      },
      "checkpoints": [ "..." ]
    }
  ],
  "heatmap": {
    "hours": 49,
    "start_time": "2026-12-20T08:00:00+00:00",
    "points": [ "..." ]
  }
}
```

## Environment Variables & Deployment

### Backend (`backend/config/settings.py`)

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DJANGO_SECRET_KEY` | Insecure dev key | Set a strong random secret in production |
| `DJANGO_DEBUG` | `True` | Set to `False` in production (enables HTTPS/HSTS/secure cookies) |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Comma-separated allowed hostnames |
| `CORS_ALLOWED_ORIGINS` | All origins when `DEBUG=True` | Comma-separated frontend origins (e.g. `https://app.example.com`) |
| `SECURE_SSL_REDIRECT` | `True` (when `DEBUG=False`) | Redirect HTTP to HTTPS behind a TLS proxy |

For production, install a WSGI server such as `gunicorn` (not included in `requirements.txt`) and run `gunicorn config.wsgi`.

### Frontend

| Variable | Description |
| :--- | :--- |
| `VITE_API_URL` | Base URL of the hosted Django backend (e.g. `https://api.example.com`) |
