import { useEffect, useRef } from 'react'
import L from 'leaflet'
import { RISK_COLORS, formatDuration, formatEta } from '../constants'

function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

const HEAT_RGBA = {
  1: ['rgba(16, 185, 129, 0.30)', 'rgba(16, 185, 129, 0)'],
  2: ['rgba(245, 158, 11, 0.45)', 'rgba(245, 158, 11, 0)'],
  3: ['rgba(249, 115, 22, 0.58)', 'rgba(249, 115, 22, 0)'],
  4: ['rgba(239, 68, 68, 0.68)', 'rgba(239, 68, 68, 0)'],
  5: ['rgba(147, 51, 234, 0.78)', 'rgba(147, 51, 234, 0)'],
}

/**
 * Lightweight Canvas overlay for rendering smooth 0-48h weather risk heatmaps
 * along the trip corridor at 60fps without re-creating Leaflet DOM elements.
 */
class CorridorHeatLayer extends L.Layer {
  constructor() {
    super()
    this._points = []
    this._hour = 0
    this._visible = true
    this._canvas = null
  }

  onAdd(map) {
    this._map = map
    const canvas = L.DomUtil.create('canvas', 'corridor-heat-canvas')
    canvas.style.position = 'absolute'
    canvas.style.pointerEvents = 'none'
    this._canvas = canvas
    map.getPanes().overlayPane.appendChild(canvas)
    map.on('moveend zoomend resize', this._redraw, this)
    this._redraw()
    return this
  }

  onRemove(map) {
    map.off('moveend zoomend resize', this._redraw, this)
    if (this._canvas && this._canvas.parentNode) {
      this._canvas.parentNode.removeChild(this._canvas)
    }
    this._canvas = null
  }

  setData(points, hour, visible) {
    this._points = points || []
    this._hour = hour
    this._visible = visible
    this._redraw()
  }

  _redraw() {
    if (!this._map || !this._canvas) return
    const size = this._map.getSize()
    const topLeft = this._map.containerPointToLayerPoint([0, 0])
    L.DomUtil.setPosition(this._canvas, topLeft)

    if (this._canvas.width !== size.x || this._canvas.height !== size.y) {
      this._canvas.width = size.x
      this._canvas.height = size.y
    }

    const ctx = this._canvas.getContext('2d')
    ctx.clearRect(0, 0, size.x, size.y)
    if (!this._visible || !this._points.length) return

    const zoom = this._map.getZoom()
    const radius = Math.max(24, Math.min(72, zoom * 6.5))

    for (const pt of this._points) {
      const frame = pt.hourly?.[this._hour]
      if (!frame || frame.risk_score === 0) continue
      const pixel = this._map.latLngToContainerPoint([pt.lat, pt.lon])
      const [inner, outer] = HEAT_RGBA[frame.risk_score] || HEAT_RGBA[1]
      const grad = ctx.createRadialGradient(
        pixel.x,
        pixel.y,
        2,
        pixel.x,
        pixel.y,
        radius
      )
      grad.addColorStop(0, inner)
      grad.addColorStop(1, outer)
      ctx.fillStyle = grad
      ctx.beginPath()
      ctx.arc(pixel.x, pixel.y, radius, 0, Math.PI * 2)
      ctx.fill()
    }
  }
}

export default function RouteMap({
  routes,
  selectedRouteId,
  onSelectRoute,
  heatmap,
  forecastHour,
  showHeatmap,
  origin,
  destination,
}) {
  const containerRef = useRef(null)
  const mapRef = useRef(null)
  const heatLayerRef = useRef(null)
  const routesLayerRef = useRef(null)
  const markersLayerRef = useRef(null)
  const lastRoutesRef = useRef(null)

  useEffect(() => {
    const map = L.map(containerRef.current, {
      center: [39.5, -96.5],
      zoom: 4,
      zoomControl: true,
    })

    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19,
    }).addTo(map)

    const heatLayer = new CorridorHeatLayer().addTo(map)
    const routesLayer = L.layerGroup().addTo(map)
    const markersLayer = L.layerGroup().addTo(map)

    mapRef.current = map
    heatLayerRef.current = heatLayer
    routesLayerRef.current = routesLayer
    markersLayerRef.current = markersLayer

    return () => {
      map.remove()
    }
  }, [])

  // Update heatmap data/hour smoothly without touching routes or markers
  useEffect(() => {
    if (heatLayerRef.current) {
      heatLayerRef.current.setData(heatmap?.points, forecastHour, showHeatmap)
    }
  }, [heatmap, forecastHour, showHeatmap])

  // Render routes, checkpoints, and origin/destination pins
  useEffect(() => {
    const map = mapRef.current
    const routesLayer = routesLayerRef.current
    const markersLayer = markersLayerRef.current
    if (!map || !routesLayer || !markersLayer) return

    routesLayer.clearLayers()
    markersLayer.clearLayers()

    if (!routes || routes.length === 0) return

    const bounds = L.latLngBounds([])

    const ordered = [...routes].sort((a, b) =>
      a.id === selectedRouteId ? 1 : b.id === selectedRouteId ? -1 : 0
    )

    for (const route of ordered) {
      const isSelected = route.id === selectedRouteId
      const color = route.summary?.has_no_travel
        ? '#9333ea'
        : route.recommended
          ? '#0f766e'
          : '#475569'

      const poly = L.polyline(route.geometry, {
        color: isSelected ? color : '#94a3b8',
        weight: isSelected ? 6 : 4,
        opacity: isSelected ? 0.92 : 0.6,
        dashArray: isSelected ? null : '7 7',
      })
        .on('click', () => onSelectRoute(route.id))
        .bindTooltip(
          `<strong>${escapeHtml(route.name)}${route.recommended ? ' (Recommended)' : ''}</strong><br/>` +
            `${route.distance_miles} mi • ${formatDuration(route.duration_minutes)}`,
          { sticky: true }
        )

      poly.addTo(routesLayer)
      bounds.extend(poly.getBounds())

      if (isSelected) {
        for (const cp of route.checkpoints) {
          const fill = RISK_COLORS[cp.risk_level] || '#10b981'
          const marker = L.circleMarker([cp.lat, cp.lon], {
            radius: cp.risk_score >= 4 ? 7.5 : 5.5,
            color: '#ffffff',
            weight: 1.5,
            fillColor: fill,
            fillOpacity: 0.95,
          })

          const loadTag = cp.load_adjusted
            ? `<div style="color:#b91c1c;font-weight:600;margin-top:3px;">Load-weight rule escalated risk</div>`
            : ''

          const wxBody = cp.weather_missing
            ? `<div style="color:#b45309;font-weight:600;">Forecast unavailable for this ETA</div>`
            : `<div><b>Wind:</b> ${cp.wind_mph} mph (${escapeHtml(cp.factors.wind)})</div>
               <div><b>Rain:</b> ${cp.rain_in} in/hr (${escapeHtml(cp.factors.rain)})</div>
               <div><b>Snow:</b> ${cp.snow_in} in/hr (${escapeHtml(cp.factors.snow)})</div>`

          marker.bindPopup(
            `<div style="min-width:190px;font-size:12px;line-height:1.45;">
              <div style="font-weight:700;font-size:13px;margin-bottom:4px;">
                Mile ${cp.mile_marker} — <span style="color:${fill}">${escapeHtml(cp.risk_level)}</span>
              </div>
              <div><b>ETA:</b> ${escapeHtml(formatEta(cp.eta))}</div>
              ${wxBody}
              ${loadTag}
            </div>`
          )
          marker.addTo(markersLayer)
        }
      }
    }

    if (origin) {
      L.circleMarker([origin.lat, origin.lon], {
        radius: 8,
        color: '#0f172a',
        weight: 2.5,
        fillColor: '#ffffff',
        fillOpacity: 1,
      })
        .bindTooltip(`Origin: ${escapeHtml(origin.label)}`, { direction: 'top' })
        .addTo(markersLayer)
    }

    if (destination) {
      L.circleMarker([destination.lat, destination.lon], {
        radius: 8,
        color: '#0f766e',
        weight: 2.5,
        fillColor: '#14b8a6',
        fillOpacity: 1,
      })
        .bindTooltip(`Destination: ${escapeHtml(destination.label)}`, { direction: 'top' })
        .addTo(markersLayer)
    }

    // Only auto-fit map bounds when new route results arrive, preserving user zoom/pan on route switch
    if (lastRoutesRef.current !== routes && bounds.isValid()) {
      lastRoutesRef.current = routes
      map.fitBounds(bounds, { padding: [44, 44] })
    }
  }, [routes, selectedRouteId, origin, destination, onSelectRoute])

  return <div ref={containerRef} className="map-container" aria-label="Interactive route and weather map" />
}
