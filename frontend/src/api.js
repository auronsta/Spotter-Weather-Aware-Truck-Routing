const BASE_URL = import.meta.env.VITE_API_URL || ''

export async function suggestPlaces(query, signal) {
  if (!query || query.trim().length < 2) return []
  const res = await fetch(
    `${BASE_URL}/api/geocode/?q=${encodeURIComponent(query.trim())}`,
    { signal }
  )
  if (!res.ok) return []
  const data = await res.json()
  return data.results || []
}

export async function planRoute(payload) {
  const res = await fetch(`${BASE_URL}/api/plan-route/`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  const data = await res.json()
  if (!res.ok) {
    throw new Error(data.error || 'Failed to plan route')
  }
  return data
}
