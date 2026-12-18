export const URGENCY = {
  CRITICAL: { color: 'var(--critical)', label: 'Critical' },
  HIGH: { color: 'var(--high)', label: 'High' },
  MEDIUM: { color: 'var(--medium)', label: 'Medium' },
}
export const URGENCY_ORDER = ['CRITICAL', 'HIGH', 'MEDIUM']
export const ACTIVE = ['CLAIMED', 'IN_TRANSIT']

export const REASONS = {
  HUB_STOCK_EXHAUSTED: 'That hub no longer has enough blankets.',
  SHELTER_NEED_FILLED: 'That shelter no longer needs that many.',
  TARGET_NEED_FILLED: 'The new shelter no longer needs that many.',
  CLAIM_STATE_CHANGED: 'The claim changed in the meantime.',
  REROUTE_CONFLICT: 'Shelters kept changing. Try again.',
  LEASE_EXPIRED: 'The 90 s lease ran out and the blankets went back to the hub.',
  INVALID_TRANSITION: 'That step is not allowed from the current status.',
  FORBIDDEN: 'Coordinators only. Enforced by the API, not just hidden in the UI.',
  REQUEST_ID_CONFLICT: 'Request id already used by another account.',
  SERVICE_UNAVAILABLE: 'API is busy (throttled). Try again.',
  BUSY: 'Heavy contention. Try again.',
}

export const explain = (err) => REASONS[err?.code] || err?.message || 'Something went wrong'

/** Seconds of lease left, from server time (local clock + offset), capped at the lease length. */
export function leaseLeft(claim, nowMs, offset, leaseSeconds) {
  if (claim.status !== 'CLAIMED' || claim.expires_at == null) return null
  const serverNow = nowMs / 1000 + (offset || 0)
  return Math.min(leaseSeconds, Math.max(0, claim.expires_at - serverNow))
}

export function serverClock(nowMs, offset) {
  return new Date(nowMs + (offset || 0) * 1000).toLocaleTimeString('en-GB', { timeZone: 'Asia/Kolkata', hour12: false })
}

export const byId = (list, key) => Object.fromEntries((list || []).map((x) => [x[key], x]))

export function haversineKm(a, b) {
  const rad = (d) => (d * Math.PI) / 180
  const h = Math.sin(rad(b.lat - a.lat) / 2) ** 2 + Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lng - a.lng) / 2) ** 2
  return 2 * 6371.0088 * Math.asin(Math.sqrt(h))
}

export const fmtAgo = (epoch, nowS) => {
  const s = Math.max(0, Math.round(nowS - epoch))
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ago` : `${Math.floor(s / 3600)}h ago`
}
