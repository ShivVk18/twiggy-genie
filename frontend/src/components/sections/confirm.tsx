import { AnimatePresence, motion } from 'motion/react'
import { Minus, Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Section, Split } from '@/components/section'
import { DELIVERY, LIMIT, useCart } from '@/lib/cart'
import { dishById, rupees } from '@/lib/menu'
import { goTo, setMood } from '@/mascot/engine'

export function Confirm() {
  const { items, total, approval, wasReset, change, approve } = useCart()
  const rows = Object.entries(items)
  const big = total > LIMIT
  const status =
    approval === 'done' ? 'Approved. This is a sample, so no order was placed.'
    : approval === 'first' ? `That’s over ${rupees(LIMIT)}, so he needs a second yes.`
    : wasReset ? 'The bill changed, so your yes was cleared.'
    : !total ? 'The bill is empty. Add a dish to continue.'
    : big ? `Over ${rupees(LIMIT)}: he will ask twice.` : 'Waiting for your yes.'

  return (
    <Section id="confirm" tone="ivory" glyph="cutlery" mood="happy">
      <Split id="confirm" title="Nothing happens until you say yes" text="You see the full bill first. Change anything and he asks again.">
        <div className="rounded-3xl bg-secondary p-5 sm:p-8">
          <h3 className="text-xl">Sample bill</h3>
          <ul data-lenis-prevent className="mt-3 max-h-[34svh] min-h-34 overflow-y-auto">
            {rows.map(([id, q]) => {
              const d = dishById(id)
              return (
                <li key={id} className="flex items-center gap-x-2 border-b border-border py-2.5 sm:gap-x-3">
                  <span className="min-w-0 flex-1">{d.name}</span>
                  <span className="flex shrink-0 items-center">
                    <Button variant="ghost" size="icon" aria-label={`One less ${d.name}`} onClick={() => change(id, -1)}><Minus /></Button>
                    <span className="w-7 text-center tabular-nums" aria-label={`Quantity ${q}`}>{q}</span>
                    <Button variant="ghost" size="icon" aria-label={`One more ${d.name}`} disabled={q >= 20} onClick={() => change(id, 1)}><Plus /></Button>
                  </span>
                  <span className="w-15 text-right sm:w-17 tabular-nums">{rupees(d.price * q)}</span>
                </li>
              )
            })}
            {!rows.length && (
              <li className="flex items-center justify-between py-4">Nothing here yet
                <Button variant="outline" size="sm" onClick={() => change('dosa', 1)}>Add a dosa</Button>
              </li>
            )}
          </ul>
          {!!total && <p className="mt-3 flex justify-between text-muted-foreground"><span>Delivery, sample fee</span><span className="tabular-nums">{rupees(DELIVERY)}</span></p>}
          <div className="mt-4 flex flex-wrap items-end justify-between gap-x-4">
            <span className="pb-2 text-lg">Total</span>
            <span className="overflow-clip text-6xl leading-[1.1] font-medium tracking-tighter tabular-nums sm:text-8xl">
              <AnimatePresence mode="popLayout" initial={false}>
                <motion.span key={total} initial={{ y: 24, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -24, opacity: 0 }} transition={{ duration: 0.22 }} className="block">
                  {rupees(total)}
                </motion.span>
              </AnimatePresence>
            </span>
          </div>
          <p role="status" className="mt-4 min-h-[2lh] sm:min-h-[1lh]">{status}</p>
          {approval === 'done' ? (
            <Button className="mt-3 w-full" onClick={() => goTo('track')}>Track the sample order</Button>
          ) : (
            <Button className="mt-3 w-full" disabled={!total} onClick={() => { approve(); setMood(big && approval === 'none' ? 'open' : 'heart', 2200) }}>
              {approval === 'first' ? `Yes, really order for ${rupees(total)}` : `Yes, order for ${rupees(total)}`}
            </Button>
          )}
        </div>
      </Split>
    </Section>
  )
}
