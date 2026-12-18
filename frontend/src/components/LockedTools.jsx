import { useState } from 'react'
import { send } from '../api'

const TRIES = [
  { label: 'Reset demo board', method: 'POST', path: '/admin/seed' },
  { label: 'Restock H-1 +10', method: 'POST', path: '/hubs/H-1/restock', body: { quantity: 10 } },
  { label: 'Set S-1 need to 0', method: 'PATCH', path: '/shelters/S-1', body: { needed_qty: 0 } },
]

/** Volunteers see coordinator actions and can press them: the API refuses based on the Cognito group. */
export default function LockedTools({ refresh }) {
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  async function attempt(t) {
    setBusy(true)
    try {
      const res = await send(t.method, t.path, t.body)
      setResult({ ...t, status: res.status, code: res.data.error, message: res.data.message })
    } finally {
      setBusy(false)
      refresh()
    }
  }

  return (
    <section className="panel locked">
      <h2>Coordinator tools <span className="lock">locked</span></h2>
      <p className="muted">
        Your Cognito account is in <b>volunteers</b>. These buttons are not hidden: press one and the API refuses it.
      </p>
      <div className="locked-buttons">
        {TRIES.map((t) => (
          <button key={t.path} className="btn btn-sm btn-ghost" disabled={busy} onClick={() => attempt(t)}>{t.label}</button>
        ))}
      </div>
      {result && (
        <p className={`locked-result mono ${result.status === 403 ? 'denied' : ''}`} role="alert">
          {result.method} {result.path} → HTTP {result.status} {result.code} · {result.message}
        </p>
      )}
    </section>
  )
}
