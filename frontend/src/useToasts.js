import { useCallback, useState } from 'react'

let seq = 0

export function useToasts() {
  const [toasts, setToasts] = useState([])
  const push = useCallback((kind, text) => {
    const id = ++seq
    setToasts((t) => [...t.slice(-3), { id, kind, text }])
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === 'error' ? 7000 : 4500)
  }, [])
  return { toasts, push }
}
