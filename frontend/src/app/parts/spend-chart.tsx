import { useState } from 'react'
import { rupees } from '../format'
import type { OrderBrief } from '../types'

const MONTHS = 6
const IST = { timeZone: 'Asia/Kolkata' } as const
const key = (at: Date) => at.toLocaleDateString('en-CA', { year: 'numeric', month: '2-digit', ...IST })

/** What was spent in each of the last months. Orders that never happened cost nothing. */
export function monthly(orders: OrderBrief[], now = new Date()) {
  const [year, month] = key(now).split('-').map(Number)
  return Array.from({ length: MONTHS }, (_, i) => {
    const first = new Date(Date.UTC(year, month - MONTHS + i, 1, 12))
    const mine = orders.filter((o) => !['CANCELLED', 'SCHEDULE_FAILED'].includes(o.status) && key(new Date(o.created_at)) === key(first))
    return {
      name: first.toLocaleDateString('en-IN', { month: 'short', ...IST }),
      orders: mine.length,
      total: mine.reduce((sum, o) => sum + o.total, 0),
    }
  })
}

export function SpendChart({ orders }: { orders: OrderBrief[] }) {
  const [over, setOver] = useState<number | null>(null)
  const months = monthly(orders)
  const most = Math.max(...months.map((m) => m.total), 1)
  const shown = months[over ?? MONTHS - 1]
  return (
    <section aria-labelledby="spent" className="rounded-3xl bg-ivory p-5">
      <h2 id="spent" className="text-[0.9375rem] tracking-normal text-muted-foreground">Spent in {shown.name}</h2>
      <p className="mt-0.5 flex items-baseline justify-between gap-3">
        <span className="text-3xl font-medium tracking-tight">{rupees(shown.total)}</span>
        <span className="text-[0.9375rem] text-muted-foreground">{shown.orders} {shown.orders === 1 ? 'order' : 'orders'}</span>
      </p>
      <div aria-hidden="true" className="mt-4 grid grid-cols-6 gap-1.5" onPointerLeave={() => setOver(null)}>
        {months.map((m, i) => (
          <div key={m.name} onPointerEnter={() => setOver(i)} className="grid gap-1.5">
            <div className="flex h-24 items-end border-b border-border">
              {m.total > 0 && <div className={`grow w-full rounded-t-sm transition-colors ${shown === m ? 'bg-primary' : 'bg-primary/45'}`} style={{ height: `${Math.max(4, (m.total / most) * 100)}%` }} />}
            </div>
            <span className={`rounded-full text-center text-xs leading-5 ${shown === m ? 'bg-espresso text-ivory' : 'text-muted-foreground'}`}>{m.name}</span>
          </div>
        ))}
      </div>
      <table className="sr-only">
        <caption>Spent in each month</caption>
        <tbody>{months.map((m) => <tr key={m.name}><th scope="row">{m.name}</th><td>{rupees(m.total)}</td><td>{m.orders} orders</td></tr>)}</tbody>
      </table>
    </section>
  )
}
