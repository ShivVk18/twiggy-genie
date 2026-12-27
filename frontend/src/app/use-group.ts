import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, call, explain, request } from './api'
import { readEvents } from './sse'
import type { Group } from './types'
import { isFinal } from './use-order'

const SILENCE_MS = 45_000
const isOver = (g: Group) => g.status === 'cancelled' || g.status === 'expired' || (!!g.tracking && isFinal(g.tracking.status))
const isGone = (error: unknown) => error instanceof ApiError && error.code === 'GROUP_NOT_FOUND'

/** One group order, kept up to date. Each event holds the whole group, so a lost line loses nothing. */
export function useGroup(id: string) {
  const [group, setGroup] = useState<Group | null>(null)
  const [connected, setConnected] = useState(true)
  const [problem, setProblem] = useState('')
  const [gone, setGone] = useState(false)
  const [busy, setBusy] = useState(false)
  const newest = useRef<Group | null>(null)
  const waiting = useRef(0) // taps that the server has not answered yet
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const path = `/api/groups/${id}`

  const take = useCallback((next: Group) => {
    if (newest.current && next.version < newest.current.version) return // older than what is shown
    newest.current = next
    if (!waiting.current) setGroup(next)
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

    const follow = async () => {
      const line = new AbortController()
      const end = () => line.abort()
      signal.addEventListener('abort', end)
      let timer = 0
      const alive = () => { clearTimeout(timer); timer = window.setTimeout(end, SILENCE_MS) }
      try {
        const response = await request(`${path}/events`, { signal: line.signal })
        setConnected(true)
        alive()
        for await (const event of readEvents(response.body!, alive)) {
          if (event.event === 'gone') return setGone(true)
          if (event.event === 'group') take(event.data as Group)
        }
      } finally {
        clearTimeout(timer)
        signal.removeEventListener('abort', end)
      }
    }

    void (async () => {
      for (let failures = 0; !signal.aborted; ) {
        try {
          await follow()
          failures = 0
          if (newest.current && isOver(newest.current)) return
          await pause(1000)
        } catch (error) {
          if (signal.aborted) return
          if (isGone(error)) return setGone(true)
          setConnected(false)
          await pause(Math.min(15_000, 1000 * 2 ** failures++))
        }
      }
    })()
    return () => {
      control.abort()
      wake()
      window.removeEventListener('online', online)
    }
  }, [path, take])

  const failed = useCallback(async (error: unknown) => {
    if (isGone(error)) return setGone(true)
    setProblem(explain(error))
    await call<Group>(path).then((now) => { newest.current = now }, () => {})
  }, [path])

  /** One after the other, so that quick taps arrive in the order they were made. Shown at once. */
  const setItem = useCallback((member: string, dish: { id: string; name: string; price: number; veg_type: string }, quantity: number, note?: string) => {
    setProblem('')
    waiting.current++
    setGroup((g) => g && withItem(g, member, dish, quantity, note))
    queue.current = queue.current.then(async () => {
      try {
        take(await call<Group>(`${path}/members/${member}/items/${encodeURIComponent(dish.id)}`, { method: 'PUT', body: { quantity, note } }))
      } catch (error) {
        await failed(error)
      } finally {
        waiting.current--
        if (!waiting.current && newest.current) setGroup(newest.current)
      }
    })
  }, [path, take, failed])

  /** For the buttons that must not be pressed twice. Resolves to null when it did not work. */
  const act = useCallback(async <T,>(action: string, options: { method?: string; body?: unknown } = {}): Promise<T | null> => {
    setProblem('')
    setBusy(true)
    try {
      await queue.current // every tap so far counts
      const answer = await call<T>(`${path}/${action}`, { method: 'POST', ...options })
      if (answer && typeof answer === 'object' && 'version' in answer) take(answer as unknown as Group)
      return answer ?? ({} as T)
    } catch (error) {
      await failed(error)
      if (newest.current) setGroup(newest.current)
      return null
    } finally {
      setBusy(false)
    }
  }, [path, take, failed])

  return { group, connected, problem, gone, busy, setItem, act }
}

function withItem(group: Group, member: string, dish: { id: string; name: string; price: number; veg_type: string }, quantity: number, note?: string): Group {
  const members = group.members.map((m) => {
    if (m.id !== member) return m
    const old = m.items.find((i) => i.dish_id === dish.id)
    const item = { dish_id: dish.id, name: dish.name, price: dish.price, veg_type: dish.veg_type, blocked: old?.blocked ?? false, quantity, line_total: dish.price * quantity, note: note ?? old?.note ?? null }
    const items = (old ? m.items.map((i) => (i === old ? item : i)) : [...m.items, item]).filter((i) => i.quantity > 0)
    return { ...m, items, total: items.reduce((sum, i) => sum + i.line_total, 0) }
  })
  return { ...group, members, total: members.reduce((sum, m) => sum + m.total, 0) }
}
