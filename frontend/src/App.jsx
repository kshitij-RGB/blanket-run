import { useCallback, useEffect, useState } from 'react'
import { currentUser, logout } from './auth'
import ClaimForm from './components/ClaimForm'
import CopilotPanel from './components/CopilotPanel'
import ConcurrencyLab from './components/ConcurrencyLab'
import CoordinatorPanel from './components/CoordinatorPanel'
import Explainer from './components/Explainer'
import Header from './components/Header'
import Ledger from './components/Ledger'
import LockedTools from './components/LockedTools'
import Login from './components/Login'
import RerouteBanner from './components/RerouteBanner'
import SupplyMap from './components/SupplyMap'
import Toasts from './components/Toasts'
import { ACTIVE } from './lib'
import { useBoard, useNow } from './useBoard'
import { useToasts } from './useToasts'

export default function App() {
  const [user, setUser] = useState(undefined) // undefined while checking the stored session
  useEffect(() => {
    currentUser().then(setUser)
  }, [])

  if (user === undefined) return <div className="boot">Blanket Run</div>
  if (!user) return <Login onLogin={setUser} />
  return <Board user={user} onLogout={async () => { await logout(); setUser(null) }} />
}

function Board({ user, onLogout }) {
  const { board, error, lastOk, refresh, push, lastPush } = useBoard(true)
  const { toasts, push: toast } = useToasts()
  const now = useNow(250)
  const [labOpen, setLabOpen] = useState(false)
  const [recommendations, setRecommendations] = useState({})
  const closeLab = useCallback(() => setLabOpen(false), [])

  useEffect(() => {
    if (error?.status === 401) onLogout()
  }, [error, onLogout])

  // When the earliest lease runs out, fetch the board: GET /board expires it on the spot (exact to the second),
  // instead of waiting for the next poll or for EventBridge Scheduler.
  useEffect(() => {
    if (!board) return
    const ends = board.claims.filter((c) => c.status === 'CLAIMED').map((c) => c.expires_at)
    if (!ends.length) return
    const serverNow = Date.now() / 1000 + (board.offset || 0)
    const id = setTimeout(refresh, Math.max(0, Math.min(...ends) - serverNow) * 1000 + 300)
    return () => clearTimeout(id)
  }, [board, refresh])

  const onShelterResult = (d) => {
    if (d.reroute_required) setRecommendations((r) => ({ ...r, [d.shelter.shelter_id]: d.recommended_shelters }))
  }

  return (
    <div className="app">
      <Header user={user} board={board} lastOk={lastOk} error={error} now={now} push={push} lastPush={lastPush} onLab={() => setLabOpen(true)} onLogout={onLogout} />
      {!board ? (
        <main className="loading">{error ? `Cannot reach the API: ${error.message}` : 'Loading board…'}</main>
      ) : (
        <main className="layout">
          {user.isCoordinator && (
            <RerouteBanner board={board} recommendations={recommendations} refresh={refresh} toast={toast} />
          )}
          <div className="col-map">
            <SupplyMap hubs={board.hubs} shelters={board.shelters} claims={board.claims.filter((c) => ACTIVE.includes(c.status))} />
            <Explainer />
          </div>
          <div className="col-side">
            {!user.isCoordinator && <ClaimForm board={board} refresh={refresh} toast={toast} />}
            <Ledger board={board} user={user} now={now} refresh={refresh} toast={toast} />
            {user.isCoordinator ? (
              <>
                {board.copilot && <CopilotPanel refresh={refresh} toast={toast} />}
                <CoordinatorPanel board={board} refresh={refresh} toast={toast} onShelterResult={onShelterResult} />
              </>
            ) : (
              <LockedTools refresh={refresh} />
            )}
          </div>
        </main>
      )}
      <ConcurrencyLab open={labOpen} onClose={closeLab} user={user} refresh={refresh} />
      <Toasts toasts={toasts} />
    </div>
  )
}
