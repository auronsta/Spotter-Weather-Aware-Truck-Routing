import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Info,
  Layers,
  MapPin,
  Navigation,
  Pause,
  Play,
  Route as RouteIcon,
  Wind,
} from 'lucide-react'
import { planRoute } from './api'
import ErrorBoundary from './components/ErrorBoundary'
import LocationInput from './components/LocationInput'
import RouteMap from './components/RouteMap'
import {
  RISK_COLORS,
  RISK_ORDER,
  formatDuration,
  formatEta,
} from './constants'

function defaultLocalDatetime() {
  const now = new Date()
  now.setMinutes(now.getMinutes() - now.getTimezoneOffset())
  return now.toISOString().slice(0, 16)
}

export default function App() {
  const [origin, setOrigin] = useState('Chicago, IL')
  const [destination, setDestination] = useState('Denver, CO')
  const [originCoords, setOriginCoords] = useState(null)
  const [destCoords, setDestCoords] = useState(null)
  const [departureTime, setDepartureTime] = useState(defaultLocalDatetime)
  const [loadWeight, setLoadWeight] = useState('42000')
  const [intervalMiles, setIntervalMiles] = useState(25)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  const [selectedRouteId, setSelectedRouteId] = useState(null)

  const [forecastHour, setForecastHour] = useState(0)
  const [showHeatmap, setShowHeatmap] = useState(true)
  const [playing, setPlaying] = useState(false)

  useEffect(() => {
    if (!playing) return
    const timer = setInterval(() => {
      setForecastHour((h) => (h >= 48 ? 0 : h + 1))
    }, 350)
    return () => clearInterval(timer)
  }, [playing])

  const selectedRoute = useMemo(() => {
    if (!result?.routes?.length) return null
    return (
      result.routes.find((r) => r.id === selectedRouteId) || result.routes[0]
    )
  }, [result, selectedRouteId])

  const allNoTravel = useMemo(() => {
    if (!result?.routes?.length) return false
    return result.routes.every((r) => r.summary?.has_no_travel)
  }, [result])

  const sliderTimestamp = useMemo(() => {
    if (!result?.heatmap?.start_time) return ''
    const d = new Date(result.heatmap.start_time)
    d.setHours(d.getHours() + forecastHour)
    return d.toLocaleString(undefined, {
      weekday: 'short',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    })
  }, [result, forecastHour])

  const handleSubmit = async (e) => {
    e.preventDefault()
    setError('')

    const cleanOrigin = origin.trim()
    const cleanDest = destination.trim()
    if (!cleanOrigin || !cleanDest) {
      setError('Please enter both an origin and destination.')
      return
    }
    const numericWeight = Number(loadWeight)
    if (Number.isNaN(numericWeight) || numericWeight < 0 || numericWeight > 200000) {
      setError('Load weight must be between 0 and 200,000 lbs.')
      return
    }

    setLoading(true)
    setPlaying(false)
    try {
      const parsedDep = new Date(departureTime)
      if (Number.isNaN(parsedDep.getTime())) {
        throw new Error('Please select a valid departure date and time.')
      }
      const data = await planRoute({
        origin: cleanOrigin,
        destination: cleanDest,
        origin_coords: originCoords,
        dest_coords: destCoords,
        departure_time: parsedDep.toISOString(),
        load_weight: numericWeight,
        interval_miles: intervalMiles,
      })
      setResult(data)
      setSelectedRouteId(data.routes?.[0]?.id || null)
      setForecastHour(0)
    } catch (err) {
      setError(err.message || 'Unable to compute routes')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Trip planner and route analysis">
        <header className="brand-header">
          <div className="brand-title">
            <span className="spotter-dots" aria-hidden="true">
              <span className="dot red" />
              <span className="dot teal" />
              <span className="dot light" />
            </span>
            <span>spotter</span>
            <span className="brand-pill">Weather Routing</span>
          </div>
          <p className="brand-sub">
            Route safety intelligence for freight &amp; heavy loads
          </p>
        </header>

        <form className="trip-form" onSubmit={handleSubmit} noValidate>
          <LocationInput
            id="origin"
            label="Origin"
            value={origin}
            placeholder="City, state or address"
            onChange={setOrigin}
            onSelectCoords={setOriginCoords}
          />

          <LocationInput
            id="destination"
            label="Destination"
            value={destination}
            placeholder="City, state or address"
            onChange={setDestination}
            onSelectCoords={setDestCoords}
          />

          <div className="field-row">
            <div className="field">
              <label htmlFor="departure">Departure</label>
              <input
                id="departure"
                type="datetime-local"
                value={departureTime}
                onChange={(e) => setDepartureTime(e.target.value)}
                required
              />
            </div>

            <div className="field">
              <label htmlFor="weight">Load Weight (lbs)</label>
              <input
                id="weight"
                type="number"
                min="0"
                max="200000"
                step="500"
                value={loadWeight}
                onChange={(e) => setLoadWeight(e.target.value)}
                required
              />
            </div>
          </div>

          <div className="field">
            <span className="field-label" id="interval-label">
              Weather Sampling Interval
            </span>
            <div
              className="interval-group"
              role="group"
              aria-labelledby="interval-label"
            >
              {[10, 25, 50].map((val) => (
                <button
                  key={val}
                  type="button"
                  aria-pressed={intervalMiles === val}
                  className={intervalMiles === val ? 'active' : ''}
                  onClick={() => setIntervalMiles(val)}
                >
                  {val} mi
                </button>
              ))}
            </div>
          </div>

          <button className="submit-btn" type="submit" disabled={loading}>
            <Navigation size={16} aria-hidden="true" />
            {loading ? 'Analyzing Routes & Weather...' : 'Analyze 3 Routes'}
          </button>

          {error && (
            <div className="error-banner" role="alert">
              {error}
            </div>
          )}
        </form>

        {loading && (
          <div className="skeleton-wrap" aria-live="polite" aria-label="Loading route options">
            <div className="skeleton-card" />
            <div className="skeleton-card" />
            <div className="skeleton-card" />
          </div>
        )}

        {!loading && result && (
          <section className="results-section" aria-live="polite">
            {result.recommendation_reason && (
              <div
                className={`reason-banner ${allNoTravel ? 'danger' : 'safe'}`}
                role="status"
              >
                {allNoTravel ? (
                  <AlertTriangle size={15} aria-hidden="true" />
                ) : (
                  <Info size={15} aria-hidden="true" />
                )}
                <span>{result.recommendation_reason}</span>
              </div>
            )}

            <div className="section-heading">
              <RouteIcon size={15} aria-hidden="true" />
              <span>Route Options ({result.routes.length})</span>
            </div>

            <div className="route-cards">
              {result.routes.map((route) => {
                const isSelected = route.id === selectedRoute?.id
                const s = route.summary
                return (
                  <button
                    key={route.id}
                    type="button"
                    aria-pressed={isSelected}
                    className={`route-card ${isSelected ? 'selected' : ''}`}
                    onClick={() => setSelectedRouteId(route.id)}
                  >
                    <div className="route-card-top">
                      <span className="route-name">{route.name}</span>
                      <div className="badges">
                        {route.recommended && (
                          <span className="badge badge-rec">
                            <CheckCircle2 size={12} aria-hidden="true" /> Recommended
                          </span>
                        )}
                        {s.has_no_travel && (
                          <span className="badge badge-notravel">
                            <AlertTriangle size={12} aria-hidden="true" /> No Travel (
                            {s.no_travel_miles} mi)
                          </span>
                        )}
                        {s.missing_weather_checkpoints > 0 && (
                          <span className="badge badge-missing">
                            Missing Forecast ({s.missing_weather_checkpoints})
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="route-metrics-grid">
                      <div className="metric-box">
                        <span className="metric-label">Distance</span>
                        <span className="metric-val">{route.distance_miles} mi</span>
                      </div>
                      <div className="metric-box">
                        <span className="metric-label">Drive Time</span>
                        <span className="metric-val">{formatDuration(route.duration_minutes)}</span>
                      </div>
                      <div className="metric-box">
                        <span className="metric-label">Avg Risk</span>
                        <span className="metric-val">{s.avg_risk} / 5</span>
                      </div>
                    </div>

                    {route.distance_miles > 0 && (
                      <div
                        className="risk-bar"
                        aria-label={`Risk breakdown: ${s.low_miles} Low, ${s.moderate_miles} Moderate, ${s.high_miles} High, ${s.severe_miles} Severe, ${s.no_travel_miles} No Travel miles`}
                      >
                        {[
                          ['Low', s.low_miles],
                          ['Moderate', s.moderate_miles],
                          ['High', s.high_miles],
                          ['Severe', s.severe_miles],
                          ['No Travel', s.no_travel_miles],
                        ]
                          .filter(([, mi]) => mi > 0)
                          .map(([lvl, mi]) => (
                            <span
                              key={lvl}
                              style={{
                                width: `${Math.max(4, (mi / route.distance_miles) * 100)}%`,
                                backgroundColor: RISK_COLORS[lvl],
                              }}
                              title={`${lvl}: ${mi} mi`}
                            />
                          ))}
                      </div>
                    )}

                    <div className="route-risk-pills">
                      <span className="pill severe">
                        Severe: {s.severe_miles} mi
                      </span>
                      <span className="pill high">High: {s.high_miles} mi</span>
                      <span className="pill mod">
                        Mod: {s.moderate_miles} mi
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>

            {selectedRoute && (
              <div className="checkpoints-panel">
                <div className="section-heading">
                  <Wind size={15} aria-hidden="true" />
                  <span>
                    {selectedRoute.name} Checkpoints (
                    {selectedRoute.checkpoints.length})
                  </span>
                </div>
                <div className="checkpoint-list">
                  {selectedRoute.checkpoints.map((cp) => (
                    <div key={cp.index} className="cp-row">
                      <div className="cp-left">
                        <span
                          className="cp-dot"
                          style={{
                            backgroundColor: RISK_COLORS[cp.risk_level],
                          }}
                        />
                        <div>
                          <div className="cp-mile">
                            Mile {cp.mile_marker} • {cp.risk_level}
                            {cp.load_adjusted ? ' (Load)' : ''}
                          </div>
                          <div className="cp-eta">
                            <Clock size={11} aria-hidden="true" /> {formatEta(cp.eta)}
                          </div>
                        </div>
                      </div>
                      <div className="cp-wx">
                        {cp.weather_missing ? (
                          <span className="cp-missing">No forecast</span>
                        ) : (
                          <>
                            <span>{cp.wind_mph} mph</span>
                            <span>
                              R:{cp.rain_in}&quot; S:{cp.snow_in}&quot;
                            </span>
                          </>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        )}
      </aside>

      <main className="map-area">
        <ErrorBoundary>
          <RouteMap
            routes={result?.routes || []}
            selectedRouteId={selectedRoute?.id}
            onSelectRoute={setSelectedRouteId}
            heatmap={result?.heatmap}
            forecastHour={forecastHour}
            showHeatmap={showHeatmap}
            origin={result?.origin}
            destination={result?.destination}
          />
        </ErrorBoundary>

        {!result && !loading && (
          <div className="map-empty-hint">
            <MapPin size={16} aria-hidden="true" />
            <span>
              Enter trip details and click <strong>Analyze 3 Routes</strong> to
              inspect corridor weather risk.
            </span>
          </div>
        )}

        <div className="legend-card" aria-label="Weather risk color legend">
          <div className="legend-title">Weather Risk</div>
          <div className="legend-items">
            {RISK_ORDER.map((lvl) => (
              <div key={lvl} className="legend-item">
                <span
                  className="legend-swatch"
                  style={{ backgroundColor: RISK_COLORS[lvl] }}
                />
                <span>{lvl}</span>
              </div>
            ))}
          </div>
        </div>

        {result?.heatmap?.points?.length > 0 && (
          <div className="slider-bar" role="region" aria-label="48-hour forecast slider">
            <div className="slider-header">
              <div className="slider-controls">
                <button
                  type="button"
                  className="icon-btn"
                  onClick={() => setPlaying((p) => !p)}
                  aria-label={playing ? 'Pause 48-hour forecast' : 'Play 48-hour forecast'}
                  title={playing ? 'Pause forecast' : 'Play 48h forecast'}
                >
                  {playing ? <Pause size={15} /> : <Play size={15} />}
                </button>
                <span className="slider-label">
                  Corridor Forecast: <strong>+{forecastHour}h</strong> (
                  {sliderTimestamp})
                </span>
              </div>

              <button
                type="button"
                aria-pressed={showHeatmap}
                className={`toggle-btn ${showHeatmap ? 'active' : ''}`}
                onClick={() => setShowHeatmap((v) => !v)}
              >
                <Layers size={14} aria-hidden="true" />
                Heatmap {showHeatmap ? 'On' : 'Off'}
              </button>
            </div>

            <input
              type="range"
              min="0"
              max="48"
              step="1"
              value={forecastHour}
              aria-label="Forecast hour offset from departure (0 to 48 hours)"
              onChange={(e) => {
                setPlaying(false)
                setForecastHour(Number(e.target.value))
              }}
              className="forecast-range"
            />
            <div className="range-ticks">
              <span>0h</span>
              <span>12h</span>
              <span>24h</span>
              <span>36h</span>
              <span>48h</span>
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
