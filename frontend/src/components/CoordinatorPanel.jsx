import { useEffect, useState } from 'react'
import { send } from '../api'
import { REASONS, URGENCY } from '../lib'

export default function CoordinatorPanel({ board, refresh, toast, onShelterResult }) {
  const [confirmReset, setConfirmReset] = useState(false)
  const [busy, setBusy] = useState(null)
  const [restock, setRestock] = useState({})
  const [need, setNeed] = useState({})

  useEffect(() => {
    if (!confirmReset) return
    const id = setTimeout(() => setConfirmReset(false), 4000)
    return () => clearTimeout(id)
  }, [confirmReset])

  async function run(key, method, path, body, onOk) {
    setBusy(key)
    try {
      const res = await send(method, path, body)
      if (res.status === 200) onOk(res.data)
      else toast('error', `${res.status} · ${REASONS[res.data.error] || res.data.message}`)
    } catch (err) {
      toast('error', `Network error: ${err.message}`)
    } finally {
      setBusy(null)
      refresh()
    }
  }

  const sum = (list, key) => list.reduce((n, x) => n + x[key], 0)
  const onRoad = board.claims.filter((c) => c.status === 'IN_TRANSIT').reduce((n, c) => n + c.quantity, 0)

  return (
    <section className="panel coord">
      <h2>Coordinator</h2>
      <div className="totals">
        <Total label="On shelves" value={sum(board.hubs, 'available_qty')} />
        <Total label="Open need" value={sum(board.shelters, 'open_need')} tone="need" />
        <Total label="On the road" value={onRoad} tone="road" />
        <Total label="Delivered" value={sum(board.shelters, 'delivered_qty')} tone="ok" />
      </div>

      <h3>Hubs</h3>
      <ul className="rows">
        {board.hubs.map((h) => {
          const q = restock[h.hub_id] ?? '10'
          return (
            <li key={h.hub_id} className="row">
              <span className="row-name"><b>{h.hub_id}</b> {h.name}</span>
              <span className="row-num mono">{h.available_qty}</span>
              <input className="row-input" inputMode="numeric" value={q} aria-label={`Restock ${h.hub_id} by`}
                onChange={(e) => setRestock({ ...restock, [h.hub_id]: e.target.value.replace(/\D/g, '') })} />
              <button className="btn btn-sm" disabled={!!busy || !(Number(q) >= 1)}
                onClick={() => run(`r${h.hub_id}`, 'POST', `/hubs/${h.hub_id}/restock`, { quantity: Number(q) },
                  (d) => toast('ok', `${h.hub_id} restocked to ${d.hub.available_qty}.`))}>
                Restock
              </button>
            </li>
          )
        })}
      </ul>

      <h3>Shelters</h3>
      <ul className="rows">
        {board.shelters.map((s) => {
          const n = need[s.shelter_id] ?? String(s.needed_qty)
          const changed = Number(n) !== s.needed_qty
          return (
            <li key={s.shelter_id} className="row" style={{ '--u': URGENCY[s.urgency]?.color }}>
              <span className="row-name"><i className="u-dot" /><b>{s.shelter_id}</b> {s.name}</span>
              <span className="row-num mono" title="committed / needed">{s.reserved_qty}/{s.needed_qty}</span>
              <input className="row-input" inputMode="numeric" value={n} aria-label={`${s.shelter_id} needed blankets`}
                onChange={(e) => setNeed({ ...need, [s.shelter_id]: e.target.value.replace(/\D/g, '') })} />
              <button className="btn btn-sm" disabled={!!busy || !changed || n === ''}
                onClick={() => run(`n${s.shelter_id}`, 'PATCH', `/shelters/${s.shelter_id}`, { needed_qty: Number(n) }, (d) => {
                  setNeed((prev) => Object.fromEntries(Object.entries(prev).filter(([k]) => k !== s.shelter_id)))
                  onShelterResult(d)
                  toast(d.reroute_required ? 'warn' : 'ok', d.reroute_required
                    ? `${s.shelter_id} now needs ${d.shelter.needed_qty} but ${d.shelter.reserved_qty} are committed. Reroute below.`
                    : `${s.shelter_id} need set to ${d.shelter.needed_qty}.`)
                })}>
                Set need
              </button>
            </li>
          )
        })}
      </ul>

      <div className="reset">
        {confirmReset ? (
          <button className="btn btn-danger" disabled={!!busy}
            onClick={() => run('seed', 'POST', '/admin/seed', null, () => { setConfirmReset(false); toast('ok', 'Demo board reset.') })}>
            Confirm: clear all claims and reset stock
          </button>
        ) : (
          <button className="btn btn-ghost" onClick={() => setConfirmReset(true)}>Reset demo board…</button>
        )}
      </div>
    </section>
  )
}

function Total({ label, value, tone }) {
  return (
    <div className={`total ${tone ? `total-${tone}` : ''}`}>
      <span className="mono">{value}</span>
      <small>{label}</small>
    </div>
  )
}
