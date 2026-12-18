import { useEffect, useState } from 'react'
import { idToken } from '../auth'
import { send } from '../api'
import { tripLabel } from '../lib'

const N = 5
const QTY = 10
const HUB = 'H-1'
const SHELTER = 'S-2'

/**
 * Re-seeds the board, then fires 5 POST /claims at the same instant from this browser
 * (Promise.all, fresh crypto.randomUUID each, performance.now latency) for 10 blankets each from
 * a hub holding 20. Exactly 2 can win.
 */
export default function ConcurrencyLab({ open, onClose, user, refresh }) {
  const [phase, setPhase] = useState('idle') // idle | seeding | firing | done | error
  const [rows, setRows] = useState([])
  const [after, setAfter] = useState(null)
  const [start, setStart] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  async function run() {
    setRows([])
    setAfter(null)
    setError('')
    setPhase('seeding')
    try {
      const token = await idToken()
      const seeded = await send('POST', '/admin/seed', null, token)
      if (seeded.status !== 200) throw new Error(`Reset failed: HTTP ${seeded.status} ${seeded.data.error || ''}`)
      const hub0 = seeded.data.hubs.find((h) => h.hub_id === HUB)
      const shelter0 = seeded.data.shelters.find((s) => s.shelter_id === SHELTER)
      setStart({ stock: hub0.available_qty, need: shelter0.open_need })

      setPhase('firing')
      let order = 0
      const results = await Promise.all(
        Array.from({ length: N }, async (_, i) => {
          const body = { request_id: crypto.randomUUID(), hub_id: HUB, shelter_id: SHELTER, quantity: QTY }
          const res = await send('POST', '/claims', body, token)
          return { i: i + 1, ...res, done: ++order, request_id: body.request_id }
        }),
      )
      setRows(results)
      const board = await send('GET', '/board', null, token)
      setAfter({
        hub: board.data.hubs.find((h) => h.hub_id === HUB),
        shelter: board.data.shelters.find((s) => s.shelter_id === SHELTER),
      })
      setPhase('done')
    } catch (err) {
      setError(err.message)
      setPhase('error')
    } finally {
      refresh()
    }
  }

  const wins = rows.filter((r) => r.status === 200).sort((a, b) => a.done - b.done)
  const refused = rows.filter((r) => r.status === 409)
  const offered = refused.find((r) => r.data.alternate_hubs?.length)?.data.alternate_hubs || []
  const chain = start ? [start.stock, ...wins.map((_, k) => start.stock - (k + 1) * QTY)] : []
  const expectedWins = start ? Math.min(N, Math.floor(start.stock / QTY), Math.floor(start.need / QTY)) : 0
  const pass = phase === 'done' && after && wins.length === expectedWins && refused.length === N - expectedWins &&
    after.hub.available_qty === start.stock - expectedWins * QTY && after.shelter.reserved_qty === expectedWins * QTY

  return (
    <>
      <div className={`scrim ${open ? 'scrim-open' : ''}`} onClick={onClose} />
      <aside className={`drawer ${open ? 'drawer-open' : ''}`} aria-hidden={!open} aria-label="Concurrency Lab">
        <div className="drawer-head">
          <h2>Concurrency Lab</h2>
          <button className="btn btn-ghost btn-sm" onClick={onClose}>Close</button>
        </div>
        <p className="muted">
          {N} volunteers tap <b>Claim {QTY}</b> on {HUB} → {SHELTER} at the same instant. {HUB} holds 20, so only 2 can win.
          Each tap is a real HTTPS request: API Gateway → Lambda → one DynamoDB transaction.
        </p>
        <ol className="lab-steps">
          <li className={phase === 'seeding' ? 'now' : start ? 'did' : ''}>Reset the board (POST /admin/seed)</li>
          <li className={phase === 'firing' ? 'now' : rows.length ? 'did' : ''}>Fire {N} × POST /claims in parallel</li>
          <li className={after ? 'did' : ''}>Read the board back (GET /board)</li>
        </ol>

        {user.isCoordinator ? (
          <button className="btn btn-primary lab-run" onClick={run} disabled={phase === 'seeding' || phase === 'firing'}>
            {phase === 'seeding' ? 'Resetting…' : phase === 'firing' ? 'Firing…' : phase === 'idle' ? `Reset board & fire ${N} claims` : 'Run again'}
          </button>
        ) : (
          <p className="why-disabled">Coordinator login needed: the lab resets the whole board first.</p>
        )}
        {error && <p className="form-error">{error}</p>}

        {rows.length > 0 && (
          <table className="lab-table">
            <thead>
              <tr><th>#</th><th>HTTP</th><th>Result</th><th title="TransactionConflict retries inside Lambda">Retries</th><th>Latency</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.i} className={r.status === 200 ? 'won' : 'lost'}>
                  <td>{r.i}</td>
                  <td className="mono">{r.status}</td>
                  <td>{r.status === 200 ? 'CLAIMED' : r.data.error || r.data.message}</td>
                  <td className="mono">{r.data.retries ?? '–'}</td>
                  <td className="mono">{Math.round(r.ms)} ms{r.data.cold_start ? ' ❄' : ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        {rows.length > 0 && <p className="lab-note">{latencyNote(rows)}</p>}
        {offered.length > 0 && (
          <div className="chips lab-alts">
            <span>Refused claims were offered:</span>
            {offered.map((h) => (
              <span key={h.hub_id} className="chip chip-static">{h.hub_id} · {h.available_qty} on shelf · {tripLabel(h)}</span>
            ))}
          </div>
        )}

        {after && (
          <div className="lab-result">
            <p className="chain mono">
              {HUB} stock {chain.map((v, k) => <span key={k}>{k ? ' → ' : ''}{v}</span>)}
              {' · '}now <b>{after.hub.available_qty}</b>
            </p>
            <p className="mono">{SHELTER} reserved {after.shelter.reserved_qty} · open need {after.shelter.open_need}</p>
            <p className="mono">{wins.length} × 200 · {refused.length} × 409{rows.length - wins.length - refused.length ? ` · ${rows.length - wins.length - refused.length} other` : ''}</p>
            <p className={`verdict ${pass ? 'pass' : 'fail'}`}>
              {pass ? `PASS: ${expectedWins} claims won, ${N - expectedWins} refused, no blanket promised twice` : 'FAIL: unexpected outcome (see rows)'}
            </p>
          </div>
        )}
      </aside>
    </>
  )
}

/** Explain latency from what this run actually reported, never a canned claim. */
function latencyNote(rows) {
  const retried = rows.filter((r) => r.data.retries > 0)
  const cold = rows.filter((r) => r.data.cold_start)
  const parts = []
  if (retried.length) {
    parts.push(`${retried.length} request${retried.length > 1 ? 's' : ''} hit real DynamoDB contention (TransactionConflict: another claim was writing the same hub at that instant) and retried after a random backoff, which adds latency.`)
  } else {
    parts.push('No TransactionConflict this run: DynamoDB serialised the 5 transactions without cancelling any.')
  }
  if (cold.length) parts.push(`❄ = Lambda cold start (new instance, about +0.5 s) on ${cold.length} request${cold.length > 1 ? 's' : ''}.`)
  return parts.join(' ')
}
