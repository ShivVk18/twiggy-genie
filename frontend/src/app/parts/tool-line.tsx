import { useId, useState } from 'react'
import {
  Ban, CalendarClock, ChevronDown, CircleAlert, History, LoaderCircle, PackageCheck, PackageX, ReceiptText, Search,
  ShieldCheck, ShoppingBag, Store, Truck, UtensilsCrossed, Wrench, type LucideIcon,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import { seconds } from '../format'
import type { ToolPart } from '../turns'

const ICONS: Record<string, LucideIcon> = {
  search_restaurants: Search,
  list_restaurants: Store,
  get_menu: UtensilsCrossed,
  add_to_cart: ShoppingBag,
  view_cart: ShoppingBag,
  update_cart_item: ShoppingBag,
  clear_cart: ShoppingBag,
  preview_order: ReceiptText,
  preview_new_time: CalendarClock,
  place_order: PackageCheck,
  track_order: Truck,
  cancel_order: PackageX,
  get_order_history: History,
  save_allergies: ShieldCheck,
}
const BLOCKED = new Set(['ALLERGEN_BLOCKED', 'DIET_BLOCKED'])

function Data({ name, value }: { name: string; value: unknown }) {
  return (
    <div>
      <dt className="text-muted-foreground">{name}</dt>
      <dd>
        <pre tabIndex={0} aria-label={name} className="max-h-56 overflow-auto font-mono text-sm leading-relaxed break-words whitespace-pre-wrap">
          {JSON.stringify(value, null, 2)}
        </pre>
      </dd>
    </div>
  )
}

/** One tool call: what it did, in plain words. Its input and result are a click away. */
export function ToolLine({ part }: { part: ToolPart }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const state = part.ok === null ? 'running' : part.ok ? 'done' : BLOCKED.has(part.code ?? '') ? 'blocked' : 'failed'
  const Icon = { running: LoaderCircle, done: ICONS[part.tool] ?? Wrench, blocked: Ban, failed: CircleAlert }[state]
  return (
    <div data-tool={part.tool} data-state={state} className="appear text-[0.9375rem] [[data-tool]+&]:-mt-3">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => setOpen(!open)}
        className="-mx-2 flex min-h-11 w-[calc(100%+1rem)] cursor-pointer items-center gap-2.5 rounded-lg px-2 py-1.5 text-left text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground"
      >
        <Icon aria-hidden="true" className={cn('size-4 shrink-0', state === 'running' && 'animate-spin')} />
        <span className="min-w-0 flex-1 break-words">
          {part.summary}{state === 'running' && '…'}
          {state === 'failed' && <span className="sr-only"> (failed)</span>}
          {part.ms !== null && <span className="ml-1.5 whitespace-nowrap tabular-nums">{seconds(part.ms)}</span>}
        </span>
        <ChevronDown aria-hidden="true" className={cn('size-4 shrink-0 transition-transform', open && 'rotate-180')} />
      </button>
      <div id={id} hidden={!open}>
        {open && (
          <dl className="on-dark mt-1 mb-2 grid gap-3 rounded-2xl bg-background p-4 text-foreground">
            <div>
              <dt className="text-muted-foreground">Tool</dt>
              <dd className="font-mono text-sm">{part.tool}</dd>
            </div>
            <Data name="Input" value={part.input} />
            {part.result && <Data name="Result" value={part.result} />}
          </dl>
        )}
      </div>
    </div>
  )
}
