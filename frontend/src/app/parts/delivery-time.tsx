import { useId, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { cn } from '@/lib/utils'
import { indiaInput, sayInput } from '../format'
import type { Preview } from '../types'

interface Props {
  /** Left out when the last time was refused, so that there is no bill. */
  preview?: Preview
  busy: boolean
  onTime(text: string, deliverAt: string): void
  onChoosing?(choosing: boolean): void
}

/** Now, or at a time in India. Choosing only asks for a new bill, which then needs its own yes. */
export function DeliveryTime({ preview, busy, onTime, onChoosing }: Props) {
  const scheduled = !preview || !!preview.deliver_at
  const before = preview?.deliver_at ? indiaInput(preview.deliver_at) : ''
  const [later, setLater] = useState(scheduled)
  const [time, setTime] = useState(before)
  const id = useId()

  const choose = (next: boolean, value: string) => {
    setLater(next)
    setTime(value)
    onChoosing?.(next !== scheduled || (next && value !== before))
  }
  // The server checks it again. This only spares people a time that cannot work.
  const min = preview && indiaInput(preview.schedule_from, 5)
  const max = preview && indiaInput(preview.schedule_until)

  return (
    <div className={cn('grid gap-3', preview && 'mt-4 border-t border-border pt-4')}>
      <ToggleGroup type="single" variant="outline" aria-label="When to deliver" value={later ? 'later' : 'now'} disabled={busy} onValueChange={(v) => { if (v) choose(v === 'later', time) }}>
        <ToggleGroupItem value="now">Now</ToggleGroupItem>
        <ToggleGroupItem value="later">Schedule</ToggleGroupItem>
      </ToggleGroup>
      {later && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (time) onTime(`Deliver it on ${sayInput(time)}`, time) }}>
          <div className="min-w-0 flex-1 basis-56">
            <label htmlFor={id} className="mb-1 block text-[0.9375rem]">Delivery time in India (IST)</label>
            <Input id={id} type="datetime-local" required min={min} max={max} value={time} disabled={busy} onChange={(e) => choose(true, e.target.value)} />
          </div>
          <Button type="submit" variant="outline" className="h-12" disabled={busy || !time || time === before}>Show the bill for this time</Button>
        </form>
      )}
      {!later && scheduled && <Button variant="outline" className="justify-self-start" disabled={busy} onClick={() => onTime('Deliver it right away', 'now')}>Show the bill for now</Button>}
    </div>
  )
}
