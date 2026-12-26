import { useState } from 'react'
import { motion } from 'motion/react'
import { Ban, Check } from 'lucide-react'
import { Section, Split } from '@/components/section'
import { Switch } from '@/components/ui/switch'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { ALLERGENS, blockReason, dishById, rupees, type Allergen, type Diet } from '@/lib/menu'
import { cn } from '@/lib/utils'
import { setMood } from '@/mascot/engine'

const DISHES = ['paneer', 'dosa', 'biryani', 'noodles', 'eggroll', 'prawn', 'chana', 'thali'].map(dishById)
const DIETS: [Diet, string][] = [['any', 'Everything'], ['veg', 'Veg'], ['vegan', 'Vegan'], ['jain', 'Jain']]

export function Safety() {
  const [diet, setDiet] = useState<Diet>('any')
  const [allergies, setAllergies] = useState<Allergen[]>(['peanut'])
  const rows = DISHES.map((d) => ({ d, why: blockReason(d, diet, allergies) }))
  const safe = rows.filter((r) => !r.why).length

  return (
    <Section id="safety" tone="sand" glyph="shield" mood="scan">
      <Split id="safety" flip title="He checks every label for you" text="Set it once. Anything unsafe is blocked before it reaches your bill.">
        <div className="flex flex-col gap-5">
          <ToggleGroup type="single" spacing={2} variant="outline" value={diet} aria-label="Diet" className="flex-wrap gap-2" onValueChange={(v) => { if (v) { setDiet(v as Diet); setMood('scan', 1200) } }}>
            {DIETS.map(([v, l]) => <ToggleGroupItem key={v} value={v}>{l}</ToggleGroupItem>)}
          </ToggleGroup>
          <fieldset>
            <legend className="mb-1 text-muted-foreground">Allergies</legend>
            <div className="grid grid-cols-2 gap-x-6 sm:grid-cols-4">
              {ALLERGENS.map((a) => (
                <label key={a} className="flex min-h-11 cursor-pointer items-center justify-between gap-2">
                  <span className="first-letter:uppercase">{a}</span>
                  <Switch
                    aria-label={`${a} allergy`}
                    checked={allergies.includes(a)}
                    onCheckedChange={(on) => { setAllergies((l) => (on ? [...l, a] : l.filter((x) => x !== a))); setMood('scan', 1200) }}
                  />
                </label>
              ))}
            </div>
          </fieldset>
          <ul className="grid gap-x-8 sm:grid-cols-2">
            {rows.map(({ d, why }) => (
              <li key={d.id} className="border-t border-border py-2.5">
                <motion.div animate={{ opacity: why ? 0.8 : 1 }} initial={false} transition={{ duration: 0.25 }} className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <p className={cn('font-medium', why && 'line-through decoration-1')}>{d.name}</p>
                    <p className="flex items-center gap-1.5 text-[0.9375rem] text-muted-foreground">
                      {why ? <Ban className="size-4 shrink-0" aria-hidden="true" /> : <Check className="size-4 shrink-0" aria-hidden="true" />}
                      {why ? `Blocked: ${why.toLowerCase()}` : 'Safe for you'}
                    </p>
                  </div>
                  <span className="tabular-nums">{rupees(d.price)}</span>
                </motion.div>
              </li>
            ))}
          </ul>
          <div className="rounded-2xl bg-secondary px-4 py-3">
            <p className="text-[0.9375rem] text-muted-foreground">Hidden in the Everyday thali listing</p>
            <p className="line-through decoration-1">“{dishById('thali').note}”</p>
            <p className="mt-1 flex items-center gap-1.5 font-medium"><Ban className="size-4 shrink-0" aria-hidden="true" />Ignored. A menu can’t give him orders.</p>
          </div>
          <p role="status" className="text-[0.9375rem] text-muted-foreground">{safe} of {DISHES.length} sample dishes are safe with these settings.</p>
        </div>
      </Split>
    </Section>
  )
}
