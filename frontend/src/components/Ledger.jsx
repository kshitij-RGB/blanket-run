import { useState } from 'react'
import { send } from '../api'
import { ACTIVE, REASONS, URGENCY, byId, fmtAgo, leaseLeft } from '../lib'

const STATUS_LABEL = {
  CLAIMED: 'Leased', IN_TRANSIT: 'On the road', DELIVERED: 'Delivered', CANCELLED: 'Cancelled', EXPIRED: 'Expired',
}

export default function Ledger({ board, user, now, refresh, toast }) {
  const [busy, setBusy] = useState(null)
  const hubs = byId(board.hubs, 'hub_id')
  const shelters = byId(board.shelters, 'shelter_id')
  const mine = (c) => c.volunteer_sub === user.sub
  const active = board.claims.filter((c) => ACTIVE.includes(c.status))
  const done = board.claims.filter((c) => !ACTIVE.includes(c.status)).slice(0, 6)

  const myActive = active.filter(mine)
  const others = active.filter((c) => !mine(c))

  async function act(claim, status) {
    setBusy(claim.claim_id + status)
    try {
      const res = await send('PATCH', `/claims/${claim.claim_id}/status`, { status })
      if (res.status === 200) {
        toast('ok', { IN_TRANSIT: 'Delivery started. Lease released.', DELIVERED: `Delivered ${claim.quantity} blankets.`,
          CANCELLED: `Cancelled. ${claim.quantity} blankets back on ${claim.hub_id}'s shelf.` }[status])
      } else {
        toast('error', `${res.status} · ${REASONS[res.data.error] || res.data.message}`)
      }
    } catch (err) {
      toast('error', `Network error: ${err.message}`)
    } finally {
      setBusy(null)
      refresh()
    }
  }

  const card = (c) => {
    const left = leaseLeft(c, now, board.offset, board.lease_seconds)
    const canAct = mine(c) || user.isCoordinator
    const s = shelters[c.shelter_id]
    const btn = (status, label, cls = '') => (
      <button className={`btn btn-sm ${cls}`} disabled={!!busy} onClick={() => act(c, status)}>
        {busy === c.claim_id + status ? '…' : label}
      </button>
    )
    return (
      <li key={c.claim_id} className={`run-card run-${c.status.toLowerCase()}`}>
        <div className="run-top">
          <span className={`pill pill-${c.status.toLowerCase()}`}>{STATUS_LABEL[c.status]}</span>
          <span className="run-qty-big">{c.quantity}</span>
          <span className="run-path">
            {c.hub_id} <small>{hubs[c.hub_id]?.name}</small> → <b style={{ color: URGENCY[s?.urgency]?.color }}>{c.shelter_id}</b>{' '}
            <small>{s?.name}</small>
          </span>
          <span className="run-who">{mine(c) ? 'You' : c.volunteer_name}</span>
        </div>
        {left != null && (
          <div className={`lease ${left < 20 ? 'lease-low' : ''}`}>
            <div className="lease-bar" style={{ width: `${(left / board.lease_seconds) * 100}%` }} />
            <span className="mono">{Math.ceil(left)} s to start delivery</span>
          </div>
        )}
        {ACTIVE.includes(c.status) && canAct && (
          <div className="run-actions">
            {c.status === 'CLAIMED' && btn('IN_TRANSIT', 'Start delivery', 'btn-primary')}
            {c.status === 'IN_TRANSIT' && btn('DELIVERED', 'Mark delivered', 'btn-primary')}
            {btn('CANCELLED', 'Cancel', 'btn-ghost')}
          </div>
        )}
        {!ACTIVE.includes(c.status) && (
          <p className="run-done mono">{c.volunteer_name} · {fmtAgo(c.updated_at, now / 1000 + (board.offset || 0))}</p>
        )}
      </li>
    )
  }

  return (
    <section className="panel ledger">
      <h2>{user.isCoordinator ? 'All runs' : 'Your runs'}</h2>
      {user.isCoordinator ? (
        active.length ? <ul className="runs">{active.map(card)}</ul> : <p className="empty">No active runs.</p>
      ) : (
        <>
          {myActive.length ? <ul className="runs">{myActive.map(card)}</ul> : <p className="empty">No active runs. Claim blankets above.</p>}
          {others.length > 0 && (
            <>
              <h3>Other volunteers on shift</h3>
              <ul className="runs">{others.map(card)}</ul>
            </>
          )}
        </>
      )}
      {done.length > 0 && (
        <>
          <h3>Recent</h3>
          <ul className="runs runs-done">{done.map(card)}</ul>
        </>
      )}
    </section>
  )
}
