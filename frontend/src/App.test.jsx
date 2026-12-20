import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import App from './App'
import * as api from './api'
import { formatDuration, formatEta } from './constants'

vi.mock('./components/RouteMap', () => ({
  default: ({ routes, selectedRouteId, forecastHour, showHeatmap }) => (
    <div
      data-testid="mock-map"
      data-routes={routes.length}
      data-selected={selectedRouteId || ''}
      data-hour={forecastHour}
      data-heatmap={String(showHeatmap)}
    />
  ),
}))

const MOCK_RESPONSE = {
  origin: { label: 'Chicago, IL', lat: 41.88, lon: -87.63 },
  destination: { label: 'Denver, CO', lat: 39.74, lon: -104.99 },
  departure_time: '2026-12-18T08:00:00Z',
  load_weight: 42000,
  interval_miles: 25,
  recommendation_reason:
    'Route 1 selected by safety priority: 0.0 Severe mi, 0.0 High mi, avg risk 1.0, 900 min travel time.',
  routes: [
    {
      id: 'route-1',
      name: 'Route 1',
      recommended: true,
      distance_miles: 1004.4,
      duration_minutes: 900,
      summary: {
        no_travel_miles: 0,
        severe_miles: 0,
        high_miles: 0,
        moderate_miles: 0,
        low_miles: 1004.4,
        avg_risk: 1.0,
        has_no_travel: false,
        missing_weather_checkpoints: 0,
      },
      checkpoints: [
        {
          index: 0,
          mile_marker: 0,
          eta: '2026-12-18T08:00:00Z',
          risk_level: 'Low',
          risk_score: 1,
          wind_mph: 12,
          rain_in: 0,
          snow_in: 0,
          load_adjusted: false,
          weather_missing: false,
        },
      ],
    },
    {
      id: 'route-2',
      name: 'Route 2',
      recommended: false,
      distance_miles: 1050.0,
      duration_minutes: 960,
      summary: {
        no_travel_miles: 25,
        severe_miles: 0,
        high_miles: 0,
        moderate_miles: 0,
        low_miles: 1025.0,
        avg_risk: 1.2,
        has_no_travel: true,
        missing_weather_checkpoints: 0,
      },
      checkpoints: [],
    },
    {
      id: 'route-3',
      name: 'Route 3',
      recommended: false,
      distance_miles: 1080.0,
      duration_minutes: 990,
      summary: {
        no_travel_miles: 0,
        severe_miles: 50,
        high_miles: 0,
        moderate_miles: 0,
        low_miles: 1030.0,
        avg_risk: 1.4,
        has_no_travel: false,
        missing_weather_checkpoints: 0,
      },
      checkpoints: [],
    },
  ],
  heatmap: {
    hours: 49,
    start_time: '2026-12-18T08:00:00Z',
    points: [{ lat: 41.5, lon: -90.0, hourly: Array(49).fill({ risk_score: 1 }) }],
  },
}

describe('constants helpers', () => {
  it('formats durations and ETAs safely', () => {
    expect(formatDuration(45)).toBe('45m')
    expect(formatDuration(135)).toBe('2h 15m')
    expect(formatEta('')).toBe('—')
    expect(formatEta('invalid')).toBe('—')
  })
})

describe('App workflow and UI', () => {
  it('validates empty origin and negative load weight', async () => {
    render(<App />)

    fireEvent.change(screen.getByLabelText('Origin'), { target: { value: '  ' } })
    fireEvent.click(screen.getByRole('button', { name: /Analyze 3 Routes/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /enter both an origin and destination/i
    )

    fireEvent.change(screen.getByLabelText('Origin'), {
      target: { value: 'Chicago, IL' },
    })
    fireEvent.change(screen.getByLabelText(/Load Weight/i), {
      target: { value: '-500' },
    })
    fireEvent.click(screen.getByRole('button', { name: /Analyze 3 Routes/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /between 0 and 200,000 lbs/i
    )
  })

  it('submits trip, renders 3 routes, switches selection, and updates 0-48h slider', async () => {
    vi.spyOn(api, 'planRoute').mockResolvedValueOnce(MOCK_RESPONSE)
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: '10 mi' }))
    fireEvent.click(screen.getByRole('button', { name: /Analyze 3 Routes/i }))

    expect(
      await screen.findByText(/Route 1 selected by safety priority/i)
    ).toBeInTheDocument()
    expect(screen.getByText(/Route Options \(3\)/i)).toBeInTheDocument()
    expect(screen.getByText(/No Travel \(25 mi\)/i)).toBeInTheDocument()

    // Switch selected route to Route 2
    fireEvent.click(screen.getByRole('button', { name: /Route 2/i }))
    expect(screen.getByTestId('mock-map')).toHaveAttribute(
      'data-selected',
      'route-2'
    )

    // Move 0-48h slider to +36h and toggle heatmap off
    const slider = screen.getByLabelText(/Forecast hour offset/i)
    fireEvent.change(slider, { target: { value: '36' } })
    expect(screen.getByTestId('mock-map')).toHaveAttribute('data-hour', '36')

    fireEvent.click(screen.getByRole('button', { name: /Heatmap On/i }))
    expect(screen.getByTestId('mock-map')).toHaveAttribute(
      'data-heatmap',
      'false'
    )
  })

  it('displays API error messages cleanly', async () => {
    vi.spyOn(api, 'planRoute').mockRejectedValueOnce(
      new Error('Upstream routing service unavailable')
    )
    render(<App />)

    fireEvent.click(screen.getByRole('button', { name: /Analyze 3 Routes/i }))
    await waitFor(() => {
      expect(screen.getByRole('alert')).toHaveTextContent(
        /Upstream routing service unavailable/i
      )
    })
  })
})
