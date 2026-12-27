import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, Clock, Copy, MapPin, Share2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { clock, rupees } from '../format'
import { groupLink } from '../memory'
import type { Group, GroupAnswer, GroupBill } from '../types'
import type { useGroup } from '../use-group'
import { VegMark } from './veg-mark'
import { Spinner } from './loader'

interface Props {
  group: Group
  busy: boolean
  act: ReturnType<typeof useGroup>['act']
}

export function ShareLink({ group, busy, act }: Props) {
  const [copied, setCopied] = useState(false)
  const box = useRef<HTMLInputElement>(null)
  const token = groupLink.get(group.id) || location.hash.slice(1)
  const link = `${location.origin}/group#${token}`
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link)
      setCopied(true)
    } catch {
      box.current?.select() // not allowed here: ready to copy by hand
    }
  }
  if (!group.can_join) return <p className="mt-5 rounded-2xl bg-secondary px-4 py-3">The link is off, so nobody new can join.</p>
  return (
    <section aria-label="Link for friends" className="mt-5 max-w-2xl rounded-3xl bg-secondary p-4 sm:p-5">
      <h2 className="font-medium">Send this link to your friends</h2>
      {token ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Input ref={box} readOnly value={link} aria-label="Link to share" onFocus={(e) => e.target.select()} className="min-w-0 flex-1 basis-48 bg-background" />
          <Button onClick={() => void copy()}>{copied ? <Check /> : <Copy />}{copied ? 'Copied' : 'Copy'}</Button>
          {'share' in navigator && <Button variant="outline" onClick={() => void navigator.share({ title: 'Group order', url: link }).catch(() => {})}><Share2 />Share</Button>}
        </div>
      ) : <p className="mt-2">The link is only in the browser where you made this group.</p>}
      <p className="mt-3 text-[0.9375rem] text-muted-foreground">Up to {group.most_people} people, you included. It works until {clock(group.expires_at)}.</p>
      <Button variant="ghost" size="sm" className="mt-1 -ml-3 h-11" disabled={busy} onClick={() => void act('link/cancel')}>Turn the link off</Button>
    </section>
  )
}

/** The cart is locked. The host sees who pays what, and says yes. */
export function GroupBillCard({ group, busy, act }: Props) {
  const [bill, setBill] = useState<GroupBill | null>(null)
  const [second, setSecond] = useState<{ id: string; total: number } | null>(null)

  const show = useCallback(async () => {
    setSecond(null)
    setBill(await act<GroupBill>('preview'))
  }, [act])
  const asked = useRef(false)
  useEffect(() => {
    if (asked.current) return
    asked.current = true
    void show()
  }, [show])

  const yes = async (id: string) => {
    const answer = await act<GroupAnswer>('order', { body: { confirmation_id: id } })
    if (!answer) {
      setBill(null) // that yes counts no more, so show a new bill first
      setSecond(null)
    } else if (!answer.placed) setSecond({ id: answer.confirmation_id, total: answer.total })
  }
  const unlock = <Button variant="outline" disabled={busy} onClick={() => void act('unlock')}>Unlock and change</Button>

  if (!bill) {
    return (
      <section aria-label="Your bill" className="grid gap-4">
        <p>The cart is locked. Nobody can change it now.</p>
        <div className="flex flex-wrap gap-2"><Button disabled={busy} onClick={() => void show()}>{busy ? <><Spinner />One moment…</> : 'Show the bill'}</Button>{unlock}</div>
      </section>
    )
  }
  return (
    <section aria-label={second ? 'Second yes' : 'Your bill'} data-bill={second ? 'second' : 'first'} className="appear on-sand rounded-3xl bg-background p-5 sm:p-6">
      <h2 className="text-xl leading-tight tracking-tight">{second ? 'This is a large order. Are you sure?' : `The bill from ${group.restaurant.name}`}</h2>
      {!second && bill.people.map((person) => (
        <div key={person.member_id} data-share={person.name} className="mt-4">
          <h3 className="flex justify-between gap-4 border-b border-border pb-2 font-medium"><span className="min-w-0 break-words">{person.name}</span><span className="tabular-nums">{rupees(person.total)}</span></h3>
          <ul>
            {person.items.map((item) => (
              <li key={item.dish_id} className="flex items-start gap-2.5 pt-2">
                <span className="pt-1"><VegMark type={item.veg_type} /></span>
                <span className="min-w-0 flex-1 break-words">{item.quantity} × {item.name}{item.note && <span className="block text-[0.9375rem] text-muted-foreground">Note: {item.note}</span>}</span>
                <span className="tabular-nums">{rupees(item.line_total)}</span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className="mt-5 flex items-end justify-between gap-4"><span className="pb-1">Total</span><span className="text-4xl font-medium tracking-tighter tabular-nums sm:text-5xl">{rupees(second ? second.total : bill.total)}</span></p>
      {!second && (
        <div className="mt-2 grid gap-1.5 text-[0.9375rem] text-muted-foreground">
          {bill.eta_minutes !== null && <p className="flex gap-2"><Clock aria-hidden="true" className="mt-1 size-4 shrink-0" />About {bill.eta_minutes} minutes</p>}
          <p className="flex gap-2"><MapPin aria-hidden="true" className="mt-1 size-4 shrink-0" /><span className="min-w-0 break-words">{bill.address}. Only you see the address.</span></p>
          {bill.needs_second_confirmation && <p>This is a large order, so you will be asked twice.</p>}
        </div>
      )}
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <Button key={second ? 'second' : 'first'} disabled={busy} onClick={() => void yes(second ? second.id : bill.confirmation_id)}>{second ? 'Yes, I’m sure' : 'Yes, place the order'}</Button>
        {unlock}
      </div>
    </section>
  )
}
