import { useCallback, useEffect, useState, type MouseEvent } from 'react'
import { Bike, Check, ChevronDown, ShoppingBag, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { call, explain } from '../api'
import { clock, day, rupees } from '../format'
import { Genie } from '../parts/genie'
import { Header } from '../parts/header'
import { Loader } from '../parts/loader'
import { OrderCard, STATUS_NAMES } from '../parts/order-card'
import { SpendChart } from '../parts/spend-chart'
import type { Order, OrderBrief } from '../types'
import { isFinal } from '../use-order'

const DAY_MS = 24 * 60 * 60 * 1000
const TINTS = ['bg-disc-light', 'bg-sand', 'bg-sand', 'bg-disc-light']

const dayName = (iso: string, now: number) => {
  const name = day(iso)
  if (name === day(new Date(now).toISOString())) return 'Today'
  return name === day(new Date(now - DAY_MS).toISOString()) ? 'Yesterday' : name
}

/** Newest first, as the server sends them, with one heading for each day. */
function byDay(orders: OrderBrief[], now: number) {
  const days = new Map<string, OrderBrief[]>()
  for (const order of orders) {
    const name = dayName(order.created_at, now)
    days.set(name, [...(days.get(name) ?? []), order])
  }
  return [...days]
}

/** The restaurant with the most delivered orders, once there are two from it. */
function usual(orders: OrderBrief[]) {
  const places = new Map<string, { name: string; times: number }>()
  for (const { restaurant, status } of orders) {
    if (status !== 'DELIVERED') continue
    const place = places.get(restaurant.id) ?? { name: restaurant.name, times: 0 }
    place.times++
    places.set(restaurant.id, place)
  }
  const [first] = [...places.values()].sort((a, b) => b.times - a.times)
  return first?.times > 1 ? first : null
}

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

  const coming = orders?.some((o) => !isFinal(o.status) && o.status !== 'SCHEDULED')
  const some = !!orders?.length

  return (
    <>
      <Header onLogOut={onLogOut} />
      <div className={cn('mx-auto grid gap-8 px-4 py-8 sm:px-6 sm:py-12', orders?.length !== 0 ? 'max-w-3xl xl:max-w-[88rem] xl:grid-cols-[minmax(0,1fr)_23rem] xl:gap-10 xl:px-10' : 'max-w-3xl')}>
        <main className="min-w-0">
          <h1 className="text-4xl leading-[1.05] sm:text-5xl">Your orders</h1>
          {some && <p className="rise mt-3 text-lg text-muted-foreground">{coming ? 'Food is on its way.' : 'Open one to see what you had, or to order it again.'}</p>}
          <div className="mt-8">
            {problem && <div role="alert" className="grid justify-items-start gap-3"><p>{problem}</p><Button variant="outline" onClick={load}>Try again</Button></div>}
            {!orders && !problem && <Loader>Fetching your orders…</Loader>}
            {orders?.length === 0 && (
              <div className="rise on-sand grid justify-items-center gap-4 rounded-[2rem] bg-background px-6 py-12 text-center">
                <Genie mood="open" className="w-32 rounded-full" />
                <h2 className="text-3xl tracking-tight">Nothing here yet</h2>
                <p className="max-w-[36ch] text-lg text-muted-foreground">Tell Genie what you are craving, and your first order will show up here.</p>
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
                  {upcoming.map((order) => <li key={order.id}><OrderCard id={order.id} live onChange={moved} /></li>)}
                </ul>
              </section>
            )}
            {byDay(others, opened).map(([name, group]) => (
              <section key={name} aria-label={name} className="mb-8 last:mb-0">
                <h2 className="rise mb-3 text-lg tracking-tight">{name}</h2>
                <ul className="reveal grid gap-3 sm:grid-flow-dense sm:grid-cols-2">
                  {group.map((order, i) => (
                    <PastOrder key={order.id} order={order} tint={TINTS[i % TINTS.length]} open={open === order.id} onToggle={() => setOpen(open === order.id ? null : order.id)} onChange={moved} />
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </main>
        {some && <Summary orders={orders!} coming={!!coming} />}
      </div>
    </>
  )
}

interface PastOrderProps {
  order: OrderBrief
  tint: string
  open: boolean
  onToggle(): void
  onChange(order: Order): void
}

/** A card in the grid. Open, it takes the whole row and the others close the gap. */
function PastOrder({ order, tint, open, onToggle, onChange }: PastOrderProps) {
  const toggle = (e: MouseEvent<HTMLButtonElement>) => {
    const card = e.currentTarget
    onToggle()
    requestAnimationFrame(() => card.scrollIntoView({ block: 'nearest' })) // opening can move it down a row
  }
  const Icon = order.status === 'DELIVERED' ? Check : isFinal(order.status) ? X : Bike
  return (
    <li className={cn('min-w-0', open && 'sm:col-span-full')}>
      <button type="button" aria-expanded={open} onClick={toggle} className={cn('group flex w-full cursor-pointer flex-col rounded-3xl p-5 text-left', open ? 'min-h-32' : 'min-h-44', tint)}>
        <span className="flex w-full items-center gap-2.5 text-[0.9375rem]">
          <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-ivory"><Icon className="size-4.5" /></span>
          <span className="min-w-0 truncate">{STATUS_NAMES[order.status]}</span>
          <span className="ml-auto shrink-0 tabular-nums">{clock(order.created_at)}</span>
        </span>
        <span className="mt-auto block w-full pt-5 text-2xl leading-tight font-medium tracking-tight break-words">{order.restaurant.name}</span>
        <span className="mt-2 flex w-full items-center justify-between gap-3">
          <span className="text-lg font-medium tabular-nums">{rupees(order.total)}</span>
          <span aria-hidden="true" className="grid size-9 place-items-center rounded-full bg-ivory transition-colors group-hover:bg-espresso group-hover:text-ivory"><ChevronDown className={cn('size-4.5 transition-transform', open && 'rotate-180')} /></span>
        </span>
      </button>
      {open && <div className="mt-3"><OrderCard id={order.id} live again onChange={onChange} /></div>}
    </li>
  )
}

function Summary({ orders, coming }: { orders: OrderBrief[]; coming: boolean }) {
  const place = usual(orders)
  const delivered = orders.filter((o) => o.status === 'DELIVERED').length
  return (
    <aside aria-label="Your ordering" className="rise reveal on-sand flex min-w-0 flex-col gap-3 rounded-[2rem] bg-background p-4 xl:sticky xl:top-4 xl:max-h-[calc(100dvh-2rem)] xl:self-start xl:overflow-y-auto">
      <div className="grid justify-items-center gap-3 px-2 pt-4 pb-3 text-center">
        <Genie mood={coming ? 'open' : 'happy'} className="w-28 rounded-full" />
        <p className="text-xl leading-tight font-medium tracking-tight">{coming ? 'I am watching your food' : 'Hungry again?'}</p>
      </div>
      {place && (
        <div className="rounded-3xl bg-ivory p-5">
          <h2 className="text-[0.9375rem] tracking-normal text-muted-foreground">Your usual place</h2>
          <p className="mt-0.5 text-2xl leading-tight font-medium tracking-tight break-words">{place.name}</p>
          <p className="mt-1 text-[0.9375rem] text-muted-foreground">{place.times} of your {delivered} deliveries</p>
        </div>
      )}
      <SpendChart orders={orders} />
      <Button asChild className="mt-1"><a href="/chat"><ShoppingBag />Order something new</a></Button>
    </aside>
  )
}
