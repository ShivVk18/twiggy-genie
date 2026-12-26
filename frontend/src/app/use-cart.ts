import { useCallback, useRef, useState } from 'react'
import { call, explain } from './api'
import type { Cart } from './types'

const EMPTY: Cart = { restaurant: null, items: [], total: 0, eta_minutes: null }

/** The one copy of the cart on this page. Chat events, the buttons and reloads all write to it. */
export function useCart(onEdit: () => void) {
  const [cart, setCart] = useState<Cart>(EMPTY)
  const [problem, setProblem] = useState('')
  const queue = useRef<Promise<void>>(Promise.resolve())
  const latest = useRef(0)

  const show = useCallback((next: Cart) => {
    latest.current++ // an answer to an older request must not replace this
    setCart({ restaurant: next.restaurant, items: next.items, total: next.total, eta_minutes: next.eta_minutes })
  }, [])

  const refresh = useCallback(async () => {
    const mine = ++latest.current
    const next = await call<Cart>('/api/cart')
    if (mine === latest.current) setCart(next)
  }, [])

  const setQuantity = useCallback((dishId: string, quantity: number) => {
    const mine = ++latest.current
    setProblem('')
    // Shown at once. The server's answer then replaces it, with its own total and time.
    setCart((c) => {
      const items = c.items
        .map((i) => (i.dish_id === dishId ? { ...i, quantity, line_total: i.price * quantity } : i))
        .filter((i) => i.quantity > 0)
      return { ...c, items, total: items.reduce((sum, i) => sum + i.line_total, 0) }
    })
    onEdit()
    // One after the other, so that quick clicks arrive in the order they were made.
    queue.current = queue.current.then(async () => {
      try {
        const next = await call<Cart>(`/api/cart/items/${encodeURIComponent(dishId)}`, { method: 'PATCH', body: { quantity } })
        if (mine === latest.current) setCart(next)
      } catch (error) {
        setProblem(explain(error))
        await refresh().catch(() => {})
      }
    })
  }, [onEdit, refresh])

  /** Resolves when every click so far has been saved. */
  const saved = useCallback(() => queue.current, [])
  const clear = useCallback(() => show(EMPTY), [show])

  return { cart, problem, show, refresh, setQuantity, saved, clear }
}
