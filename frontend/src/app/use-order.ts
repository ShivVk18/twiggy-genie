import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, call, explain, request } from './api'
import { readEvents } from './sse'
import type { Order, Status } from './types'

const SILENCE_MS = 45_000
/** Said on window when Genie cancelled or moved an order, so that every card looks again. */
export const ORDERS_CHANGED = 'orders-changed'
export const isFinal = (status: Status) => status === 'DELIVERED' || status === 'CANCELLED' || status === 'SCHEDULE_FAILED'

/**
 * One order, kept up to date.
 *
 * Read the order first, then follow its events. When the line drops, do both again: the events begin
 * with every status so far, so nothing that happened in between is missed.
 *
 * `live` is for one order at a time. A browser allows only six open connections to a site, so other
 * orders ask again every few seconds.
 */
export function useOrder(id: string, live: boolean, onChange?: (order: Order) => void) {
  const [order, setOrder] = useState<Order | null>(null)
  const [connected, setConnected] = useState(true)
  const [problem, setProblem] = useState('')
  const seen = useRef<Status | null>(null)
  const report = useRef(onChange)
  useEffect(() => { report.current = onChange })

  const show = useCallback((next: Order) => {
    setOrder(next)
    if (seen.current && seen.current !== next.status) report.current?.(next)
    seen.current = next.status
  }, [])

  useEffect(() => {
    const control = new AbortController()
    const { signal } = control
    let wake = () => {}
    const pause = (ms: number) => new Promise<void>((done) => {
      const timer = setTimeout(done, ms)
      wake = () => { clearTimeout(timer); done() }
    })
    const online = () => wake()
    window.addEventListener('online', online)
    // A scheduled order can wait for days. Asking all that time would keep the database awake.
    let waiting = false
    const look = () => { if (waiting && document.visibilityState === 'visible') wake() }
    window.addEventListener(ORDERS_CHANGED, look)
    document.addEventListener('visibilitychange', look)

    const follow = async () => {
      const line = new AbortController()
      const end = () => line.abort()
      signal.addEventListener('abort', end)
      let timer = 0
      const alive = () => { clearTimeout(timer); timer = window.setTimeout(end, SILENCE_MS) }
      try {
        const response = await request(`/api/orders/${id}/events`, { signal: line.signal })
        setConnected(true)
        alive()
        const history: Order['history'] = []
        for await (const event of readEvents(response.body!, alive)) {
          if (event.event !== 'status') continue
          history.push(event.data as Order['history'][number])
          setOrder((o) => (o && history.length >= o.history.length ? { ...o, status: history.at(-1)!.status, history: [...history] } : o))
        }
      } finally {
        clearTimeout(timer)
        signal.removeEventListener('abort', end)
      }
    }

    void (async () => {
      for (let failures = 0; !signal.aborted; ) {
        try {
          const now = await call<Order>(`/api/orders/${id}`, { signal })
          setConnected(true)
          setProblem('')
          failures = 0
          show(now)
          if (isFinal(now.status)) return
          if (now.status === 'SCHEDULED') {
            waiting = true
            await pause(Math.max(3000, Date.parse(now.release_at!) - Date.now() + 1500))
            waiting = false
            continue
          }
          if (live) await follow()
          await pause(live ? 1000 : 5000)
        } catch (error) {
          if (signal.aborted) return
          if (error instanceof ApiError && (error.kind === 'expired' || error.kind === 'refused')) return setProblem(explain(error))
          setConnected(false)
          await pause(Math.min(15_000, 1000 * 2 ** failures++))
        }
      }
    })()
    return () => {
      control.abort()
      wake()
      window.removeEventListener('online', online)
      window.removeEventListener(ORDERS_CHANGED, look)
      document.removeEventListener('visibilitychange', look)
    }
  }, [id, live, show])

  // Events change the order inside setOrder, so tell the outside from here.
  useEffect(() => {
    if (!order || seen.current === order.status) return
    seen.current = order.status
    report.current?.(order)
  }, [order])

  const cancel = useCallback(async () => {
    setProblem('')
    try {
      show(await call<Order>(`/api/orders/${id}/cancel`, { method: 'POST' }))
    } catch (error) {
      setProblem(error instanceof ApiError && error.code === 'CANNOT_CANCEL' ? 'It is too late to cancel: the kitchen has started.' : explain(error))
      await call<Order>(`/api/orders/${id}`).then(show, () => {})
    }
  }, [id, show])

  return { order, connected, problem, cancel }
}
