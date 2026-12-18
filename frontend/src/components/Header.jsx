import { POLL_MS } from '../useBoard'
import { serverClock } from '../lib'

export default function Header({ user, board, lastOk, error, now, onLab, onLogout }) {
  const claims = board?.claims || []
  const leased = claims.filter((c) => c.status === 'CLAIMED')
  const onRoad = claims.filter((c) => c.status === 'IN_TRANSIT')
  const age = now - lastOk
  const link = !lastOk || (error && age > POLL_MS) ? 'offline' : age > POLL_MS * 2.5 ? 'stale' : 'live'
  const sum = (list) => list.reduce((n, c) => n + c.quantity, 0)

  return (
    <header className="top">
      <div className="brand">Blanket<span>Run</span></div>
      <div className="stats">
        <Stat label="Server time" value={board ? serverClock(now, board.offset) : '--:--:--'} mono />
        <Stat label="Leased" value={`${leased.length}`} sub={`${sum(leased)} blankets`} tone="leased" />
        <Stat label="On the road" value={`${onRoad.length}`} sub={`${sum(onRoad)} blankets`} tone="road" />
        <div className={`link link-${link}`} title={error ? error.message : `Polling every ${POLL_MS / 1000}s`}>
          <i /> {link === 'live' ? 'Live' : link === 'stale' ? 'Stale' : 'Offline'}
        </div>
      </div>
      <div className="who">
        <button className="btn btn-ghost lab-btn" onClick={onLab}>Concurrency Lab</button>
        <span className={`role role-${user.isCoordinator ? 'coord' : 'vol'}`}>{user.isCoordinator ? 'Coordinator' : 'Volunteer'}</span>
        <span className="who-name">{user.name}</span>
        <button className="btn btn-ghost" onClick={onLogout}>Sign out</button>
      </div>
    </header>
  )
}

function Stat({ label, value, sub, mono, tone }) {
  return (
    <div className={`stat ${tone ? `stat-${tone}` : ''}`}>
      <span className="stat-label">{label}</span>
      <span className={`stat-value ${mono ? 'mono' : ''}`}>{value}</span>
      {sub && <span className="stat-sub">{sub}</span>}
    </div>
  )
}
