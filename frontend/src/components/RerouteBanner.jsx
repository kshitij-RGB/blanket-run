import { useState } from 'react'
import { send } from '../api'
import { ACTIVE, REASONS, URGENCY, byId, haversineKm } from '../lib'

/**
 * Shown to coordinators while a shelter has more blankets committed than it now needs.
 * Recommendations come from PATCH /shelters (server); after a reload we rank locally the same way
 * (highest open need, then nearest).
 */
export default function RerouteBanner({ board, recommendations, refresh, toast }) {
  const [busy, setBusy] = useState(null)
  const shelters = byId(board.shelters, 'shelter_id')
  const over = board.shelters
    .map((s) => ({ s, claims: board.claims.filter((c) => c.shelter_id === s.shelter_id && ACTIVE.includes(c.status)) }))
    .filter(({ s, claims }) => s.reserved_qty > s.needed_qty && claims.length)
  if (!over.length) return null

  const ranked = (from) => {
    const recs = recommendations[from.shelter_id] ||
      board.shelters.filter((t) => t.shelter_id !== from.shelter_id && t.open_need > 0)
        .map((t) => ({ ...t, distance_km: Math.round(haversineKm(from, t) * 10) / 10 }))
        .sort((a, b) => b.open_need - a.open_need || a.distance_km - b.distance_km)
    // Live open need from the latest board, not the stale snapshot.
    return recs.map((r) => ({ ...r, open_need: shelters[r.shelter_id]?.open_need ?? 0 }))
  }

  async function act(key, method, path, body, okText) {
    setBusy(key)
    try {
      const res = await send(method, path, body)
      if (res.status === 200) toast('ok', okText)
      else toast('error', `${res.status} · ${REASONS[res.data.error] || res.data.message}`)
    } finally {
      setBusy(null)
      refresh()
    }
  }

  return (
    <section className="reroute" role="alert">
      {over.map(({ s, claims }) => {
        const recs = ranked(s)
        return (
          <div key={s.shelter_id} className="reroute-block">
            <p className="reroute-head">
              <b>Reroute needed:</b> {s.shelter_id} {s.name} now needs {s.needed_qty} but {s.reserved_qty} are committed.
              Move or cancel {s.reserved_qty - s.needed_qty}.
            </p>
            <ul>
              {claims.map((c) => {
                const target = recs.find((r) => r.open_need >= c.quantity)
                return (
                  <li key={c.claim_id}>
                    <span className="mono">{c.quantity}</span> from {c.hub_id} · {c.volunteer_name} · {c.status === 'IN_TRANSIT' ? 'on the road' : 'leased'}
                    {target ? (
                      <button className="btn btn-sm btn-primary" disabled={!!busy} style={{ '--u': URGENCY[target.urgency]?.color }}
                        onClick={() => act(c.claim_id + 'r', 'POST', `/claims/${c.claim_id}/reroute`, { new_shelter_id: target.shelter_id },
                          `Rerouted ${c.quantity} to ${target.shelter_id}.`)}>
                        Reroute to {target.shelter_id} · needs {target.open_need} · {target.distance_km} km
                      </button>
                    ) : (
                      <span className="muted">No shelter needs all {c.quantity}.</span>
                    )}
                    <button className="btn btn-sm btn-ghost" disabled={!!busy}
                      onClick={() => act(c.claim_id + 'c', 'PATCH', `/claims/${c.claim_id}/status`, { status: 'CANCELLED' },
                        `Cancelled. ${c.quantity} back on ${c.hub_id}'s shelf.`)}>
                      Cancel claim
                    </button>
                  </li>
                )
              })}
            </ul>
          </div>
        )
      })}
    </section>
  )
}
