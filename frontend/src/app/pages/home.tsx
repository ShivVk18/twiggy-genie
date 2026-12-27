import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ArrowRight, ChevronRight, Clock, Plug, Plus, ReceiptText, ShoppingBag, Star } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { leaveRequest } from '@/lib/handoff'
import { cn } from '@/lib/utils'
import { call, explain } from '../api'
import { count, rupees } from '../format'
import { Genie } from '../parts/genie'
import { Header } from '../parts/header'
import { Loader } from '../parts/loader'
import { STATUS_NAMES } from '../parts/order-card'
import { SpendChart } from '../parts/spend-chart'
import { VegMark } from '../parts/veg-mark'
import type { Cart, FoundRestaurant, Me, OrderBrief, Status } from '../types'

const CARDS = 6
const TINTS = ['bg-disc-light', 'bg-sand', 'bg-sand', 'bg-disc-light']
/** How far along an order is, as the part of its card that is filled. */
const DONE: Partial<Record<Status, number>> = { SCHEDULED: 8, PLACED: 20, ACCEPTED: 40, PREPARING: 60, OUT_FOR_DELIVERY: 80, DELIVERED: 100 }

const plain = (name: string) => name.replace(/ \(.*\)$/, '')

/** The best rated, each kind of dish once, so that six cards are six ideas. */
function best(found: FoundRestaurant[]) {
  const seen = new Set<string>()
  return found
    .flatMap((r) => r.dishes.map((dish) => ({ ...dish, restaurant: r })))
    .sort((a, b) => b.rating - a.rating || (a.eta_minutes ?? 999) - (b.eta_minutes ?? 999))
    .filter((d) => !seen.has(plain(d.name)) && seen.add(plain(d.name)))
    .slice(0, CARDS)
}

export function HomePage({ me, onLogOut }: { me: Me; onLogOut(): void }) {
  const [text, setText] = useState('')
  const [cuisine, setCuisine] = useState('')
  const [cuisines, setCuisines] = useState<string[]>([])
  const [found, setFound] = useState<FoundRestaurant[] | null>(null)
  const [orders, setOrders] = useState<OrderBrief[] | null>(null)
  const [cart, setCart] = useState<Cart | null>(null)
  const [adding, setAdding] = useState('')
  const [problem, setProblem] = useState('')
  const [said, setSaid] = useState('')

  useEffect(() => {
    let old = false
    const query = new URLSearchParams({ limit: '100', ...(cuisine && { cuisine }) })
    call<{ restaurants: FoundRestaurant[] }>(`/api/search?${query}`).then((answer) => {
      if (old) return
      setFound(answer.restaurants)
      if (!cuisine) setCuisines([...new Set(answer.restaurants.map((r) => r.cuisine))].sort())
    }, (error) => { if (!old) { setFound([]); setProblem(explain(error)) } })
    return () => { old = true }
  }, [cuisine])
  useEffect(() => {
    call<OrderBrief[]>('/api/orders').then(setOrders, (error) => setProblem(explain(error)))
    call<Cart>('/api/cart').then(setCart, (error) => setProblem(explain(error)))
  }, [])

  const ask = (e: FormEvent) => {
    e.preventDefault()
    leaveRequest(text.trim())
    location.assign('/chat')
  }
  const add = useCallback(async (id: string, name: string) => {
    setProblem('')
    setSaid('')
    setAdding(id)
    try {
      setCart(await call<Cart>('/api/cart/items', { method: 'POST', body: { dish_id: id } }))
      setSaid(`${name} is in your cart.`)
    } catch (error) {
      setProblem(explain(error))
    } finally {
      setAdding('')
    }
  }, [])
  const pieces = cart?.items.reduce((n, i) => n + i.quantity, 0) ?? 0

  return (
    <>
      <Header onLogOut={onLogOut} />
      <div className="grid gap-8 px-4 py-6 sm:px-6 lg:h-dvh lg:grid-cols-[minmax(0,1fr)_21rem] lg:gap-6 lg:p-4 xl:grid-cols-[minmax(0,1fr)_23rem]">
        <main className="min-w-0 lg:overflow-y-auto lg:px-6 lg:py-8 xl:px-10">
          <h1 className="max-w-[14ch] text-5xl leading-none lg:text-6xl">{me.is_guest ? 'Hello. What are you craving?' : `Hello ${me.name}. What are you craving?`}</h1>
          <form onSubmit={ask} className="mt-6 flex max-w-2xl flex-col gap-3 sm:flex-row">
            <Input name="request" autoComplete="off" maxLength={200} aria-label="What would you like to eat?" placeholder="A light dinner under ₹300, no dairy" value={text} onChange={(e) => setText(e.target.value)} />
            <Button type="submit">Ask Genie</Button>
          </form>

          <div role="group" aria-label="Cuisine" className="reveal mt-7 flex flex-wrap gap-2">
            {['', ...cuisines].map((name) => (
              <button key={name} type="button" aria-pressed={cuisine === name} onClick={() => setCuisine(name)} className="min-h-11 cursor-pointer rounded-full bg-secondary px-5 text-[0.9375rem] font-medium transition-colors hover:bg-disc aria-pressed:bg-espresso aria-pressed:text-ivory">{name || 'All'}</button>
            ))}
          </div>

          <h2 className="mt-7 mb-3 text-lg tracking-tight">Best rated in {me.profile.city}, and fine for you</h2>
          {problem && <p role="alert" className="mb-3 rounded-2xl bg-secondary px-4 py-3">{problem}</p>}
          <p role="status" className={said ? 'mb-3' : 'sr-only'}>{said}</p>
          {!found && <Loader>Finding what is good today…</Loader>}
          {found?.length === 0 && !problem && <p className="text-muted-foreground">Nothing here fits your diet and allergies right now.</p>}
          <ul className="reveal grid gap-3 sm:grid-cols-2 min-[100rem]:grid-cols-3">
            {best(found ?? []).map((dish, i) => (
              <li key={dish.id} data-dish={dish.id} className={cn('flex min-h-44 flex-col rounded-3xl p-5', TINTS[i % TINTS.length])}>
                <p className="flex items-center gap-2.5 text-[0.9375rem]">
                  <span className="grid size-9 shrink-0 place-items-center rounded-full bg-ivory"><VegMark type={dish.veg_type} /></span>
                  <span className="min-w-0 truncate">{dish.restaurant.cuisine}</span>
                  <span className="ml-auto flex items-center gap-1 rounded-full bg-ivory px-2.5 py-1 text-sm font-medium"><Star aria-label="Rating" className="size-3.5 fill-primary text-primary" />{dish.rating}</span>
                </p>
                <h3 className="mt-auto pt-5 text-2xl leading-tight font-medium break-words">{dish.name}</h3>
                <div className="mt-2 flex items-end justify-between gap-3">
                  <p className="min-w-0 text-[0.9375rem]">
                    <span className="block truncate">{dish.restaurant.name}</span>
                    <span className="flex items-center gap-1.5"><span className="font-medium">{rupees(dish.price)}</span><Clock aria-hidden="true" className="ml-1 size-3.5" />{dish.eta_minutes} min</span>
                  </p>
                  <Button size="icon" className="rounded-full" aria-label={`Add ${dish.name} to cart`} disabled={!!adding} onClick={() => void add(dish.id, dish.name)}><Plus className="size-5" /></Button>
                </div>
              </li>
            ))}
          </ul>

          {found && <a href="/connect" className="on-dark mt-3 flex items-center gap-4 rounded-3xl bg-background p-5 text-foreground">
            <span className="grid size-11 shrink-0 place-items-center rounded-full bg-disc"><Plug aria-hidden="true" className="size-5" /></span>
            <span className="min-w-0 flex-1"><span className="block font-medium">Use Genie in your own assistant</span><span className="block text-[0.9375rem] text-muted-foreground">Claude, Codex, Antigravity, Cursor and more, over MCP</span></span>
            <ArrowRight aria-hidden="true" className="size-5 shrink-0" />
          </a>}
        </main>

        <aside aria-label="You" className="reveal on-sand flex min-w-0 flex-col gap-3 rounded-[2rem] bg-background p-4 lg:max-h-[64rem] lg:overflow-y-auto">
          <div className="grid justify-items-center gap-2 pt-4 pb-2 text-center">
            <Genie mood="happy" className="w-18 rounded-full" />
            <p className="max-w-full truncate text-xl font-medium tracking-tight">{me.name}</p>
            <p className="text-[0.9375rem] text-muted-foreground">{me.profile.city}</p>
          </div>
          <Row href="/chat" icon={<ShoppingBag className="size-4.5" />} label="Cart">{cart && (pieces ? `${count(pieces, 'item')}, ${rupees(cart.total)}` : 'Empty')}</Row>
          <Row href="/orders" icon={<ReceiptText className="size-4.5" />} label="Orders">{orders?.length}</Row>
          {orders && <SpendChart orders={orders} />}
          <h2 className="mt-2 px-1 text-lg tracking-tight">Latest orders</h2>
          {orders?.length === 0 && <p className="px-1 text-muted-foreground">Your orders will show up here.</p>}
          <ul className="reveal grid gap-3">
            {orders?.slice(0, 3).map((order) => (
              <li key={order.id}>
                <a href="/orders" className="relative block overflow-hidden rounded-3xl bg-ivory p-5">
                  <span aria-hidden="true" className="absolute inset-y-0 left-0 bg-disc-light" style={{ width: `${DONE[order.status] ?? 0}%` }} />
                  <span className="relative block">
                    <span className="flex justify-between gap-3 text-[0.9375rem]"><span>{STATUS_NAMES[order.status]}</span><span className="tabular-nums">{rupees(order.total)}</span></span>
                    <span className="mt-3 block text-lg leading-tight font-medium break-words">{order.restaurant.name}</span>
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </>
  )
}

function Row({ href, icon, label, children }: { href: string; icon: React.ReactNode; label: string; children: React.ReactNode }) {
  return (
    <a href={href} className="flex min-h-14 items-center gap-3 rounded-full bg-ivory py-2 pr-4 pl-2.5">
      <span aria-hidden="true" className="grid size-9 place-items-center rounded-full bg-disc-light">{icon}</span>
      <span className="font-medium">{label}</span>
      <span className="ml-auto text-[0.9375rem] tabular-nums text-muted-foreground">{children}</span>
      <ChevronRight aria-hidden="true" className="size-4" />
    </a>
  )
}
