import { useState } from 'react'
import { send } from '../api'
import { REASONS, URGENCY, tripLabel } from '../lib'

/**
 * Dispatch copilot (coordinators; only when the stack's CopilotEnabled flag is on).
 * The server lists the moves that are valid right now and their numbers; Amazon Bedrock (Nova) only
 * ranks up to 3 and writes the one-line reason. Apply goes through the normal transactional routes,
 * so a suggestion that went stale is refused with a 409 like any other request.
 */
export default function CopilotPanel({ refresh, toast }) {
  const [state, setState] = useState({ status: 'idle' }) // idle | loading | done | error
  const [busy, setBusy] = useState(null)
  const [results, setResults] = useState({}) // suggestion id -> {ok, text}

  async function ask() {
    setState({ status: 'loading' })
    setResults({})
    const res = await send('POST', '/copilot/suggest', {})
    if (res.status === 200) setState({ status: 'done', ...res.data, ms: res.ms })
    else setState({ status: 'error', text: `${res.status} · ${REASONS[res.data.error] || res.data.message || 'Copilot failed'}` })
  }

  async function apply(s) {
    setBusy(s.id)
    try {
      const res = s.action === 'dispatch'
        ? await send('POST', '/claims', { request_id: crypto.randomUUID(), hub_id: s.hub_id, shelter_id: s.shelter_id, quantity: s.quantity })
        : await send('POST', `/claims/${s.claim_id}/reroute`, { new_shelter_id: s.shelter_id })
      const text = res.status === 200
        ? s.action === 'dispatch' ? `Reserved ${s.quantity} from ${s.hub_id} for ${s.shelter_id} (90 s lease: assign a driver)` : `Rerouted to ${s.shelter_id}`
        : `${res.status} · ${res.data.error || ''} ${REASONS[res.data.error] || res.data.message || ''}`.trim()
      setResults((r) => ({ ...r, [s.id]: { ok: res.status === 200, text } }))
      toast(res.status === 200 ? 'ok' : 'error', text)
    } finally {
      setBusy(null)
      refresh()
    }
  }

  return (
    <section className="panel copilot">
      <div className="copilot-head">
        <h2>Dispatch copilot</h2>
        <button className="btn" onClick={ask} disabled={state.status === 'loading'}>
          {state.status === 'loading' ? 'Thinking…' : 'Suggest plan'}
        </button>
      </div>
      <p className="copilot-note">
        Moves and numbers come from the live board and Amazon Location; <b>Amazon Bedrock (Nova)</b> only ranks them and explains why.
        Apply uses the same atomic routes as everyone else.
      </p>
      {state.status === 'error' && <p className="copilot-empty">{state.text}</p>}
      {state.status === 'done' && !state.suggestions?.length && <p className="copilot-empty">{state.message || 'No suggestion right now'}</p>}
      {state.status === 'done' && state.suggestions?.length > 0 && (
        <ol className="copilot-list">
          {state.suggestions.map((s) => {
            const done = results[s.id]
            return (
              <li key={s.id} className="copilot-item" style={{ '--u': URGENCY[s.urgency]?.color }}>
                <p className="copilot-move">
                  {s.action === 'dispatch'
                    ? <>Send <b>{s.quantity}</b> from <b>{s.hub_id}</b> → <b className="u">{s.shelter_id}</b> ({s.urgency})</>
                    : <>Reroute <b>{s.quantity}</b> ({s.volunteer || 'run'}) from {s.from_shelter_id} → <b className="u">{s.shelter_id}</b> ({s.urgency})</>}
                  <span className="copilot-trip"> · {tripLabel(s)}</span>
                </p>
                <p className="copilot-reason">“{s.reason}”</p>
                <div className="copilot-actions">
                  <button className="btn btn-primary" disabled={!!busy || done?.ok} onClick={() => apply(s)}>
                    {busy === s.id ? 'Applying…' : done?.ok ? 'Applied' : 'Apply'}
                  </button>
                  {done && <span className={done.ok ? 'copilot-ok' : 'copilot-err'}>{done.text}</span>}
                </div>
              </li>
            )
          })}
        </ol>
      )}
      {state.status === 'done' && state.source === 'bedrock' && (
        <p className="copilot-meta">{state.candidates} valid moves considered · ranked by {state.model} · {Math.round(state.ms)} ms</p>
      )}
    </section>
  )
}
