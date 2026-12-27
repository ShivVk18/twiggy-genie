import type { ReactNode } from 'react'
import { ChevronDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import type { Diet } from '../types'
import { Spinner } from './loader'

export const DIETS: [Diet, string][] = [['veg', 'Veg'], ['jain', 'Jain'], ['eggetarian', 'Veg and egg'], ['nonveg', 'Everything']]
const ALLERGENS = [['peanut', 'Peanut'], ['tree_nut', 'Tree nut'], ['dairy', 'Dairy'], ['gluten', 'Gluten'], ['soy', 'Soy'], ['egg', 'Egg'], ['shellfish', 'Shellfish']]
const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']

export function DietField({ value, onChange }: { value: Diet | null; onChange(v: Diet): void }) {
  return (
    <fieldset>
      <legend className="mb-2 font-medium">What do you eat?</legend>
      <ToggleGroup type="single" spacing={2} variant="outline" value={value ?? ''} aria-label="What do you eat?" className="flex-wrap gap-2" onValueChange={(v) => { if (v) onChange(v as Diet) }}>
        {DIETS.map(([v, name]) => <ToggleGroupItem key={v} value={v}>{name}</ToggleGroupItem>)}
      </ToggleGroup>
    </fieldset>
  )
}

/** With `ask`, saying nothing is no answer: "None" is one of the choices, and it stands alone. */
export function AllergyField({ value, onChange, ask }: { value: string[]; onChange(v: string[]): void; ask?: boolean }) {
  const choose = (next: string[]) => onChange(next.at(-1) === 'none' ? ['none'] : next.filter((v) => v !== 'none'))
  return (
    <fieldset>
      <legend className="mb-2 font-medium">Any allergies?</legend>
      <ToggleGroup type="multiple" spacing={2} variant="outline" value={value} aria-label="Any allergies?" className="flex-wrap gap-2" onValueChange={choose}>
        {ask && <ToggleGroupItem value="none">None</ToggleGroupItem>}
        {ALLERGENS.map(([v, name]) => <ToggleGroupItem key={v} value={v}>{name}</ToggleGroupItem>)}
      </ToggleGroup>
      <p className="mt-2 text-[0.9375rem] text-muted-foreground">{ask ? 'Dishes with these are blocked for you. Nobody else sees your answer.' : 'Dishes with these are never ordered.'}</p>
    </fieldset>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="grid gap-2">
      <span className="font-medium">{label}{hint && <span className="font-normal text-muted-foreground"> {hint}</span>}</span>
      {children}
    </label>
  )
}

export function CityField({ value, onChange }: { value: string; onChange(v: string): void }) {
  return (
    <Field label="City">
      <span className="relative">
        <select required value={value} onChange={(e) => onChange(e.target.value)} className="h-12 w-full appearance-none rounded-xl border border-input bg-background px-4 pr-11 text-base">
          {!value && <option value="">Choose your city</option>}
          {CITIES.map((c) => <option key={c}>{c}</option>)}
        </select>
        <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-4 right-4 size-4" />
      </span>
    </Field>
  )
}

export function Submit({ busy, problem, children }: { busy: boolean; problem: string; children: ReactNode }) {
  return (
    <div className="grid gap-3">
      {problem && <p role="alert" className="rounded-xl bg-secondary px-4 py-2.5">{problem}</p>}
      <Button type="submit" disabled={busy} className="w-full sm:w-auto sm:justify-self-start sm:px-8">{busy && <Spinner />}{children}</Button>
    </div>
  )
}
