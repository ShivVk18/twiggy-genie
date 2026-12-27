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

const DAY_MS = 24 * 60 * 60 * 1000

export function OrdersPage({ onLogOut }: { onLogOut(): void }) {
  const [orders, setOrders] = useState<OrderBrief[] | null>(null)
  const [problem, setProblem] = useState('')
  const [opened] = useState(() => Date.now())
  const [open, setOpen] = useState<string | null>(null)

  const load = useCallback(() => {
    setProblem('')
    call<OrderBrief[]>('/api/orders').then((all) => {
      setOrders(all)
      // One on its way is what people come to see.
      setOpen(all.find((o) => !isFinal(o.status) && o.status !== 'SCHEDULED')?.id ?? null)
    }, (error) => setProblem(explain(error)))
  }, [])
  useEffect(load, [load])
  const moved = useCallback((order: Order) => {
    setOrders((all) => all?.map((o) => (o.id === order.id ? { ...o, ...order } : o)) ?? null)
    if (order.status === 'PLACED') setOpen(order.id) // it has just left the upcoming ones
  }, [])
  const upcoming = orders?.filter((o) => o.status === 'SCHEDULED').sort((a, b) => a.deliver_at!.localeCompare(b.deliver_at!)) ?? []
  const failed = orders?.filter((o) => o.status === 'SCHEDULE_FAILED' && Date.parse(o.deliver_at!) > opened - DAY_MS) ?? []
  const others = orders?.filter((o) => o.status !== 'SCHEDULED') ?? []

  return (
    <>
      <Header onLogOut={onLogOut} />
      <main className="mx-auto max-w-2xl px-4 xl:max-w-4xl py-8 sm:px-6 sm:py-12">
        <h1 className="mb-6 text-4xl leading-[1.05] sm:text-5xl">Your orders</h1>
        {problem && <div role="alert" className="grid justify-items-start gap-3"><p>{problem}</p><Button variant="outline" onClick={load}>Try again</Button></div>}
        {!orders && !problem && <p role="status" className="text-muted-foreground">Loading…</p>}
        {orders?.length === 0 && (
          <div className="grid justify-items-start gap-4">
            <p className="text-lg text-muted-foreground">You have not ordered anything yet.</p>
            <Button asChild><a href="/chat">Ask Genie</a></Button>
          </div>
        )}
        {failed.map((order) => (
          <p key={order.id} role="alert" className="mb-4 rounded-2xl bg-secondary px-4 py-3">Your order from {order.restaurant.name} for {order.deliver_at_ist} was not placed. {order.reason}.</p>
        ))}
        {upcoming.length > 0 && (
          <section aria-labelledby="upcoming" className="mb-10">
            <h2 id="upcoming" className="text-2xl tracking-tight">Upcoming orders</h2>
            <p className="mt-1 mb-4 text-muted-foreground">You can cancel these until the restaurant gets them. To change a time, ask Genie.</p>
            <ul className="grid gap-4">
              {upcoming.map((order) => <li key={order.id}><OrderCard id={order.id} live plain onChange={moved} /></li>)}
            </ul>
          </section>
        )}
        {upcoming.length > 0 && others.length > 0 && <h2 className="mb-3 text-2xl tracking-tight">Other orders</h2>}
        <ul>
          {others.map((order) => (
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
