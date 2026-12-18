import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api'

export const POLL_MS = 4000 // fallback when live push is down
export const SAFETY_POLL_MS = 30000 // while push is up, still poll now and then in case a notice is lost
const WS_URL = import.meta.env.VITE_WS_URL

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
  const [push, setPush] = useState(WS_URL ? 'connecting' : 'off') // connecting | live | off
  const [lastPush, setLastPush] = useState(0)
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

  // Polling: fast when there is no live push, slow safety net when there is.
  useEffect(() => {
    if (!enabled) return
    refresh()
    const id = setInterval(() => document.visibilityState === 'visible' && refresh(), push === 'live' ? SAFETY_POLL_MS : POLL_MS)
    const onVisible = () => document.visibilityState === 'visible' && refresh()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [enabled, refresh, push])

  // Live push: the WebSocket only says "board changed"; the data still comes from GET /board (Cognito-protected).
  useEffect(() => {
    if (!enabled || !WS_URL) return
    let ws
    let retry = 0
    let reconnect
    let debounce
    let closed = false
    const connect = () => {
      setPush('connecting')
      ws = new WebSocket(WS_URL)
      ws.onopen = () => {
        retry = 0
        setPush('live')
        refresh()
      }
      ws.onmessage = () => {
        // One claim touches three tables -> up to three notices: coalesce them into one fetch.
        clearTimeout(debounce)
        debounce = setTimeout(() => {
          setLastPush(Date.now())
          refresh()
        }, 120)
      }
      ws.onclose = () => {
        setPush('off')
        if (!closed) reconnect = setTimeout(connect, Math.min(30000, 1000 * 2 ** retry++))
      }
    }
    connect()
    // API Gateway drops idle sockets after 10 minutes.
    const keepAlive = setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send('{"action":"ping"}'), 5 * 60 * 1000)
    return () => {
      closed = true
      clearTimeout(reconnect)
      clearTimeout(debounce)
      clearInterval(keepAlive)
      ws?.close()
    }
  }, [enabled, refresh])

  return { board, error, lastOk, refresh, push, lastPush }
}

export function useNow(ms = 250) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), ms)
    return () => clearInterval(id)
  }, [ms])
  return now
}
