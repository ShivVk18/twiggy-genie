import { useEffect, useState } from 'react'
import { CalendarClock, Clock, MapPin } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { rupees } from '../format'
import type { Bill, BillStatus } from '../turns'
import { DeliveryTime } from './delivery-time'
import { VegMark } from './veg-mark'

const CLOSED: Record<Exclude<BillStatus, 'open'>, string> = {
  changed: 'Cart changed',
  expired: 'This bill ran out',
  answered: 'You said yes',
  old: 'No longer open',
}

interface Props {
  bill: Bill
  /** Genie is working, so no answer can be given yet. */
  busy: boolean
  last: boolean
  onYes(text: string): void
  onChange(): void
  onAskAgain(): void
  onExpired(): void
  /** Ask for this bill again, for another delivery time. */
  onTime(text: string, deliverAt: string): void
}

export function BillCard({ bill, busy, last, onYes, onChange, onAskAgain, onExpired, onTime }: Props) {
  const { status } = bill
  const open = status === 'open'
  const second = bill.kind === 'second'
  const total = second ? bill.total : bill.preview.total
  const when = second ? null : bill.preview.deliver_at_ist
  // While another time is being chosen, a yes would still be to the old one.
  const [choosing, setChoosing] = useState(false)
  const until = second ? null : bill.preview.expires_at

  useEffect(() => {
    if (!open || !until) return
    const timer = setTimeout(onExpired, Math.max(0, Date.parse(until) - Date.now()) + 1000)
    return () => clearTimeout(timer)
  }, [open, until, onExpired])

  return (
    <section aria-label={second ? 'Second yes' : 'Your bill'} data-bill={bill.kind} data-status={status} className="appear on-sand rounded-3xl bg-background p-5 sm:p-6">
      <h2 className="text-xl leading-tight tracking-tight">{second ? 'This is a large order. Are you sure?' : `Your bill from ${bill.preview.restaurant?.name ?? 'the restaurant'}`}</h2>
      {!second && (
        <ul className="mt-3">
          {bill.preview.items.map((item) => (
            <li key={item.dish_id} className="flex items-start gap-2.5 border-b border-border py-2.5">
              <span className="pt-1"><VegMark type={item.veg_type} /></span>
              <span className="min-w-0 flex-1 break-words">{item.quantity} × {item.name}</span>
              <span className="tabular-nums">{rupees(item.line_total)}</span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 flex items-end justify-between gap-4">
        <span className="pb-1">Total</span>
        <span className="text-4xl font-medium tracking-tighter tabular-nums sm:text-5xl">{rupees(total)}</span>
      </p>
      {!second && (
        <div className="mt-2 grid gap-1.5 text-[0.9375rem] text-muted-foreground">
          {when && <p className="flex gap-2 font-medium text-foreground" data-deliver-at><CalendarClock aria-hidden="true" className="mt-1 size-4 shrink-0" />{when}</p>}
          {!when && bill.preview.eta_minutes !== null && <p className="flex gap-2"><Clock aria-hidden="true" className="mt-1 size-4 shrink-0" />About {bill.preview.eta_minutes} minutes</p>}
          <p className="flex gap-2"><MapPin aria-hidden="true" className="mt-1 size-4 shrink-0" /><span className="min-w-0 break-words">{bill.preview.address}</span></p>
          {bill.preview.over_budget && <p>{rupees(bill.preview.over_budget_by)} over your usual budget. You can still order it.</p>}
          {bill.preview.needs_second_confirmation && open && <p>This is a large order, so Genie will ask you twice.</p>}
        </div>
      )}
      {!second && open && last && !bill.preview.replaces_order_id && (
        <DeliveryTime preview={bill.preview} busy={busy} onTime={onTime} onChoosing={setChoosing} />
      )}
      {!second && open && bill.preview.replaces_order_id && <p className="mt-4">Your yes moves the order to this time. Until then it stays as it is.</p>}
      {!open && <p className="mt-4 font-medium" data-closed>{CLOSED[status]}</p>}
      {(open || status === 'changed') && (
        <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
          <Button disabled={!open || busy || choosing} onClick={() => onYes(second ? 'Yes, I’m sure' : 'Yes, place the order')}>
            {second ? 'Yes, I’m sure' : 'Yes, place the order'}
          </Button>
          {open && <Button variant="outline" disabled={busy} onClick={onChange}>Change something</Button>}
          {!open && last && <Button variant="outline" disabled={busy} onClick={onAskAgain}>Show the new bill</Button>}
        </div>
      )}
      {status === 'expired' && last && <Button variant="outline" className="mt-3" disabled={busy} onClick={onAskAgain}>Show it again</Button>}
    </section>
  )
}
