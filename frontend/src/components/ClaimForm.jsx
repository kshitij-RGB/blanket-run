import { useState } from 'react'
import { send } from '../api'
import { REASONS, URGENCY, URGENCY_ORDER, byId, suggestRun, trip, tripLabel } from '../lib'

const rank = (s) => URGENCY_ORDER.indexOf(s.urgency)

export default function ClaimForm({ board, refresh, toast }) {
  // '' = follow the suggestion (re-evaluated on every poll, so it never points at an empty hub).
  const [chosenHub, setHubId] = useState('')
  const [chosenShelter, setShelterId] = useState('')
  const [qtyText, setQtyText] = useState(null) // null = follow the default
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState(null)

  const suggestion = suggestRun(board, chosenShelter)
  const shelterId = chosenShelter || suggestion.shelterId || ''
  const hubId = chosenHub || suggestion.hubId || ''
  const hubs = byId(board.hubs, 'hub_id')
  const shelters = byId(board.shelters, 'shelter_id')
  const hub = hubs[hubId]
  const shelter = shelters[shelterId]
  const fallback = hub && shelter ? Math.min(hub.available_qty, shelter.open_need) : ''
  const qtyValue = qtyText ?? String(fallback)
  const qty = Number(qtyValue)

  const pick = (setter) => (value) => {
    setter(value)
    setQtyText(null)
    setRefusal(null)
  }
  const pickHub = pick(setHubId)
  const pickShelter = pick(setShelterId)

  let reason = null
  if (!shelter) reason = 'Every shelter is covered right now.'
  else if (!hub) reason = 'No hub has blankets on the shelf. Ask a coordinator to restock.'
  else if (hub.available_qty === 0) reason = `${hub.hub_id} shelf is empty. Pick another hub.`
  else if (shelter.open_need === 0) reason = `${shelter.shelter_id} needs nothing more right now.`
  else if (!Number.isInteger(qty) || qty < 1) reason = 'Enter at least 1 blanket.'
  else if (qty > hub.available_qty) reason = `Only ${hub.available_qty} on ${hub.hub_id}'s shelf.`
  else if (qty > shelter.open_need) reason = `${shelter.shelter_id} only needs ${shelter.open_need} more.`
  else if (busy) reason = 'Claiming…'

  async function submit(e) {
    e.preventDefault()
    if (reason) return
    setBusy(true)
    setRefusal(null)
    try {
      const body = { request_id: crypto.randomUUID(), hub_id: hubId, shelter_id: shelterId, quantity: qty }
      const { status, data } = await send('POST', '/claims', body)
      if (status === 200) {
        toast('ok', `Claimed ${qty} from ${hubId} for ${shelterId}. Start delivery within ${board.lease_seconds} s.`)
        setQtyText(null)
        setHubId('')
        setShelterId('')
      } else if (status === 409) {
        setRefusal(data)
      } else {
        toast('error', `${status} · ${REASONS[data.error] || data.message || 'Claim failed'}`)
      }
    } catch (err) {
      toast('error', `Network error: ${err.message}`)
    } finally {
      setBusy(false)
      refresh()
    }
  }

  const sortedShelters = [...board.shelters].sort((a, b) => rank(a) - rank(b) || b.open_need - a.open_need)

  return (
    <form className="panel claim" onSubmit={submit}>
      <h2>Claim blankets</h2>
      <div className="claim-grid">
        <label>
          From hub
          <select value={hubId} onChange={(e) => pickHub(e.target.value)}>
            {!hubId && <option value="">No hub has stock</option>}
            {board.hubs.map((h) => (
              <option key={h.hub_id} value={h.hub_id}>
                {h.hub_id} · {h.available_qty ? `${h.available_qty} on shelf` : 'empty'}
              </option>
            ))}
          </select>
        </label>
        <label>
          To shelter
          <select value={shelterId} onChange={(e) => pickShelter(e.target.value)}>
            {!shelterId && <option value="">Every shelter is covered</option>}
            {sortedShelters.map((s) => (
              <option key={s.shelter_id} value={s.shelter_id}>
                {s.shelter_id} · {s.urgency} · {s.open_need ? `needs ${s.open_need}` : 'covered'}
              </option>
            ))}
          </select>
        </label>
        <label className="qty">
          Blankets
          <input inputMode="numeric" value={qtyValue} onChange={(e) => setQtyText(e.target.value.replace(/\D/g, ''))} aria-label="Quantity" />
        </label>
      </div>
      {hub && shelter && (
        <p className="claim-route">
          {hub.name} → <b style={{ color: URGENCY[shelter.urgency]?.color }}>{shelter.name}</b>
          <span className="claim-trip"> · {tripLabel(trip(board, hub, shelter))}{trip(board, hub, shelter).distance_source === 'road' ? ' by road' : ''}</span>
        </p>
      )}
      <div className="claim-actions">
        <button className="btn btn-primary" disabled={!!reason}>
          {busy ? 'Claiming…' : qty >= 1 && hub && shelter ? `Claim ${qty} blanket${qty === 1 ? '' : 's'}` : 'Claim'}
        </button>
        {reason && !busy && <p className="why-disabled">{reason}</p>}
        {!reason && !chosenHub && !chosenShelter && <p className="suggested">Suggested: most urgent need, nearest hub with stock</p>}
      </div>

      {refusal && (
        <div className="refusal" role="alert">
          <p><b>409 · {refusal.error}</b> {REASONS[refusal.error]}</p>
          {refusal.alternate_hubs?.length > 0 && (
            <div className="chips">
              <span>Try another hub:</span>
              {refusal.alternate_hubs.map((h) => (
                <button type="button" key={h.hub_id} className="chip" onClick={() => pickHub(h.hub_id)}>
                  {h.hub_id} · {h.available_qty} on shelf · {tripLabel(h)}
                </button>
              ))}
            </div>
          )}
          {refusal.alternate_shelters?.length > 0 && (
            <div className="chips">
              <span>Shelters still in need:</span>
              {refusal.alternate_shelters.map((s) => (
                <button type="button" key={s.shelter_id} className="chip" style={{ '--u': URGENCY[s.urgency]?.color }}
                  onClick={() => pickShelter(s.shelter_id)}>
                  {s.shelter_id} · {s.urgency} · needs {s.open_need} · {tripLabel(s)}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </form>
  )
}
