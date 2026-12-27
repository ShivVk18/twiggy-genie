import { useState } from 'react'
import { Check, RotateCcw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { leaveRequest } from '@/lib/handoff'
import { cn } from '@/lib/utils'
import { clock, rupees } from '../format'
import type { Order, Status } from '../types'
import { isFinal, useOrder } from '../use-order'
import { Loader } from './loader'

const STEPS: [Status, string][] = [
  ['PLACED', 'Placed'], ['ACCEPTED', 'Accepted'], ['PREPARING', 'Preparing'], ['OUT_FOR_DELIVERY', 'Out for delivery'], ['DELIVERED', 'Delivered'],
]
export const STATUS_NAMES: Record<Status, string> = { ...(Object.fromEntries(STEPS) as Record<Status, string>), SCHEDULED: 'Scheduled', SCHEDULE_FAILED: 'Not placed', CANCELLED: 'Cancelled' }
const CAN_CANCEL = new Set<Status>(['SCHEDULED', 'PLACED', 'ACCEPTED'])

export function Steps({ status: of, history }: Pick<Order, 'status' | 'history'>) {
  const at = new Map(history.map((h) => [h.status, h.created_at]))
  // An order that ended early shows only what happened to it.
  const happened = history.map((h): [Status, string] => [h.status, STATUS_NAMES[h.status]])
  const all: [Status, string][] = at.has('SCHEDULED') ? [['SCHEDULED', STATUS_NAMES.SCHEDULED], ...STEPS] : STEPS
  const steps = of === 'CANCELLED' || of === 'SCHEDULE_FAILED' ? happened : all
  return (
    <ol className="mt-5">
      {steps.map(([status, name], i) => {
        const time = at.get(status)
        const now = status === of
        return (
          <li key={status} aria-current={now ? 'step' : undefined} className={cn('relative flex gap-3 pb-4 last:pb-0', !time && 'text-muted-foreground')}>
            {i < steps.length - 1 && <span aria-hidden="true" className={cn('absolute top-5 -bottom-0.5 left-[0.6875rem] w-0.5', at.has(steps[i + 1][0]) ? 'bg-primary' : 'bg-border')} />}
            <span aria-hidden="true" className={cn('relative grid size-6 shrink-0 place-content-center rounded-lg border-2', time ? 'border-primary bg-primary' : 'border-border bg-background')}>
              {time && <Check className="size-3.5 text-primary-foreground" strokeWidth={3} />}
            </span>
            <span className={cn('flex-1', now && 'font-semibold')}>{name}<span className="sr-only">{time ? ', done' : ', not yet'}</span></span>
            {time && <time dateTime={time} className="text-[0.9375rem] text-muted-foreground tabular-nums">{clock(time)}</time>}
          </li>
        )
      })}
    </ol>
  )
}

/** Genie fills the cart and shows a new bill. Nothing is ordered before the yes to that. */
function orderAgain(order: Order) {
  leaveRequest(`Order the same again from ${order.restaurant.name}: ${order.items.map((i) => `${i.quantity} × ${i.name}`).join(', ')}`)
  location.assign('/chat')
}

export function OrderCard({ id, live, again, onChange }: { id: string; live: boolean; again?: boolean; onChange?(order: Order): void }) {
  const { order, connected, problem, cancel } = useOrder(id, live, onChange)
  const [asking, setAsking] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  if (!order && problem) return <p className="py-3 text-muted-foreground">{problem}</p>
  if (!order) return <Loader>{connected ? 'Loading your order…' : 'No connection. Trying again…'}</Loader>

  return (
    <section aria-label="Your order" data-order={order.status} className="on-dark appear rounded-3xl bg-background p-5 text-foreground sm:p-6">
      <h2 className="text-xl leading-tight tracking-tight">{order.restaurant.name}</h2>
      <p className="mt-1 text-[0.9375rem] break-words text-muted-foreground">
        {order.items.map((i) => `${i.quantity} × ${i.name}`).join(', ')}. {rupees(order.total)} to {order.address}
      </p>
      {order.deliver_at_ist && <p className="mt-3 font-medium" data-deliver-at>For {order.deliver_at_ist}</p>}
      {order.is_late && !isFinal(order.status) && <p className="mt-1" data-late>The restaurant got this order late. It should arrive around {order.expected_at_ist}.</p>}
      {order.reason && <p className="mt-1" data-reason>{order.status === 'SCHEDULE_FAILED' ? `This order was not placed. ${order.reason}.` : `${order.reason}.`}</p>}
      <Steps status={order.status} history={order.history} />
      {!connected && <p className="mt-4 text-[0.9375rem]">Connection lost. Reconnecting…</p>}
      {problem && <p role="alert" className="mt-4 text-[0.9375rem]">{problem}</p>}
      {again && isFinal(order.status) && (
        <Button className="mt-6 w-full sm:w-auto" onClick={() => orderAgain(order)}><RotateCcw />Order this again</Button>
      )}
      {CAN_CANCEL.has(order.status) && (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          {asking ? (
            <>
              <span className="mr-1">Cancel this order?</span>
              <Button size="sm" className="h-11" disabled={cancelling} onClick={async () => { setCancelling(true); await cancel(); setCancelling(false); setAsking(false) }}>Yes, cancel it</Button>
              <Button size="sm" variant="outline" className="h-11" onClick={() => setAsking(false)}>Keep it</Button>
            </>
          ) : <Button size="sm" variant="outline" className="h-11" onClick={() => setAsking(true)}>Cancel order</Button>}
        </div>
      )}
    </section>
  )
}
