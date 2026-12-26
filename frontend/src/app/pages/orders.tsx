import { useCallback, useEffect, useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { call, explain } from '../api'
import { clock, day, rupees } from '../format'
import { Header } from '../parts/header'
import { OrderCard, STATUS_NAMES } from '../parts/order-card'
import type { Order, OrderBrief } from '../types'
import { isFinal } from '../use-order'

export function OrdersPage({ onLogOut }: { onLogOut(): void }) {
  const [orders, setOrders] = useState<OrderBrief[] | null>(null)
  const [problem, setProblem] = useState('')
  const [open, setOpen] = useState<string | null>(null)

  const load = useCallback(() => {
    setProblem('')
    call<OrderBrief[]>('/api/orders').then((all) => {
      setOrders(all)
      // One on its way is what people come to see.
      setOpen(all.find((o) => !isFinal(o.status))?.id ?? null)
    }, (error) => setProblem(explain(error)))
  }, [])
  useEffect(load, [load])
  const moved = useCallback((order: Order) => {
    setOrders((all) => all?.map((o) => (o.id === order.id ? { ...o, status: order.status } : o)) ?? null)
  }, [])

  return (
    <>
      <Header onLogOut={onLogOut} />
      <main className="mx-auto max-w-2xl px-4 py-8 sm:px-6 sm:py-12">
        <h1 className="mb-6 text-4xl leading-[1.05] sm:text-5xl">Your orders</h1>
        {problem && <div role="alert" className="grid justify-items-start gap-3"><p>{problem}</p><Button variant="outline" onClick={load}>Try again</Button></div>}
        {!orders && !problem && <p role="status" className="text-muted-foreground">Loading…</p>}
        {orders?.length === 0 && (
          <div className="grid justify-items-start gap-4">
            <p className="text-lg text-muted-foreground">You have not ordered anything yet.</p>
            <Button asChild><a href="/chat">Ask Genie</a></Button>
          </div>
        )}
        <ul>
          {orders?.map((order) => (
            <li key={order.id} className="border-t border-border">
              <button type="button" aria-expanded={open === order.id} onClick={() => setOpen(open === order.id ? null : order.id)} className="flex min-h-18 w-full cursor-pointer items-center gap-4 py-3 text-left">
                <span className="min-w-0 flex-1">
                  <span className="block font-medium break-words">{order.restaurant.name}</span>
                  <span className="block text-[0.9375rem] text-muted-foreground">{day(order.created_at)}, {clock(order.created_at)}. {STATUS_NAMES[order.status]}</span>
                </span>
                <span className="tabular-nums">{rupees(order.total)}</span>
                <ChevronDown aria-hidden="true" className={cn('size-4 shrink-0 text-muted-foreground transition-transform', open === order.id && 'rotate-180')} />
              </button>
              {open === order.id && <div className="pb-5"><OrderCard id={order.id} live plain onChange={moved} /></div>}
            </li>
          ))}
        </ul>
      </main>
    </>
  )
}
