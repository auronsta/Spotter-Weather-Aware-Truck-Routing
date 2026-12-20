export const RISK_COLORS = {
  Low: '#10b981',
  Moderate: '#f59e0b',
  High: '#f97316',
  Severe: '#ef4444',
  'No Travel': '#9333ea',
  Unknown: '#64748b',
}

export const RISK_ORDER = ['Low', 'Moderate', 'High', 'Severe', 'No Travel']

export function formatDuration(minutes) {
  const safe = Math.max(0, Number(minutes) || 0)
  const hrs = Math.floor(safe / 60)
  const mins = Math.round(safe % 60)
  if (hrs === 0) return `${mins}m`
  return `${hrs}h ${mins}m`
}

export function formatEta(isoString) {
  if (!isoString) return '—'
  const d = new Date(isoString)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}
