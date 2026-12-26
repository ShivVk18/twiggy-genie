import { createContext, use, useCallback, useMemo, useState, type ReactNode } from 'react'
import { dishById } from './menu'

export const DELIVERY = 40
export const LIMIT = 2000

type Approval = 'none' | 'first' | 'done'
interface Cart {
  items: Record<string, number>
  total: number
  approval: Approval
  /** True when the last change threw away a yes. */
  wasReset: boolean
  change(id: string, by: number): void
  approve(): void
}
const Ctx = createContext<Cart | null>(null)

export function CartProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Record<string, number>>({ paneer: 2, dosa: 1 })
  const [approval, setApproval] = useState<Approval>('none')
  const [wasReset, setWasReset] = useState(false)
  const sub = Object.entries(items).reduce((n, [id, q]) => n + dishById(id).price * q, 0)
  const total = sub ? sub + DELIVERY : 0

  const change = useCallback((id: string, by: number) => {
    setItems((c) => {
      const q = Math.max(0, Math.min(20, (c[id] ?? 0) + by))
      const next = { ...c, [id]: q }
      if (!q) delete next[id]
      return next
    })
    setWasReset(approval !== 'none')
    setApproval('none')
  }, [approval])
  const approve = useCallback(() => {
    if (!total) return
    setWasReset(false)
    setApproval((a) => (total > LIMIT && a === 'none' ? 'first' : 'done'))
  }, [total])

  const value = useMemo(() => ({ items, total, approval, wasReset, change, approve }), [items, total, approval, wasReset, change, approve])
  return <Ctx value={value}>{children}</Ctx>
}
export const useCart = () => use(Ctx)!
