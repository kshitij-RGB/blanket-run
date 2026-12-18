import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'

export const POLL_MS = 4000

/**
 * The single board state, polled from GET /board. No optimistic updates: every mutation calls
 * refresh() and the UI shows what DynamoDB says.
 *
 * Clock: offset = server_epoch - local time at the midpoint of the request. Of the last 10 polls
 * we keep the one with the smallest round trip (least network noise), so lease countdowns don't jitter.
 */
export function useBoard(enabled) {
  const [board, setBoard] = useState(null)
  const [error, setError] = useState(null)
  const [lastOk, setLastOk] = useState(0)
  const samples = useRef([])

  const refresh = useCallback(async () => {
    const t0 = Date.now()
    try {
      const b = await api('GET', '/board')
      const t1 = Date.now()
      samples.current = [...samples.current.slice(-9), { rtt: t1 - t0, offset: b.server_epoch - (t0 + t1) / 2000 }]
      const best = samples.current.reduce((a, s) => (s.rtt < a.rtt ? s : a))
      setBoard({ ...b, offset: best.offset })
      setLastOk(Date.now())
      setError(null)
      return b
    } catch (e) {
      setError(e)
      return null
    }
  }, [])

  useEffect(() => {
    if (!enabled) return
    refresh()
    const id = setInterval(() => document.visibilityState === 'visible' && refresh(), POLL_MS)
    const onVisible = () => document.visibilityState === 'visible' && refresh()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [enabled, refresh])

  return { board, error, lastOk, refresh }
}

export function useNow(ms = 250) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}
