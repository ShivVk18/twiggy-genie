import { useState, type FormEvent } from 'react'
import { Input } from '@/components/ui/input'
import { call, explain } from '../api'
import { Header } from '../parts/header'
import { AllergyField, CityField, DietField, Field, Submit } from '../parts/profile-fields'
import type { Me } from '../types'

function ProfileForm({ me, button, onSaved }: { me: Me; button: string; onSaved(me: Me): void }) {
  const [p, setP] = useState(me.profile)
  const [budget, setBudget] = useState(me.profile.budget ? String(me.profile.budget) : '')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [saved, setSaved] = useState(false)
  const set = (more: Partial<typeof p>) => { setP({ ...p, ...more }); setSaved(false) }

  const save = async (e: FormEvent) => {
    e.preventDefault()
    setSaved(false)
    if (!p.diet) return setProblem('Choose what you eat first.')
    setProblem('')
    setBusy(true)
    try {
      const body = { diet: p.diet, allergens: p.allergens, city: p.city, address: p.address?.trim() || null, budget: budget ? Number(budget) : null }
      onSaved(await call<Me>('/api/me/profile', { method: 'PATCH', body }))
      setSaved(true)
    } catch (error) {
      setProblem(explain(error))
    } finally {
      setBusy(false)
    }
  }
  return (
    <form onSubmit={save} className="grid gap-7">
      <DietField value={p.diet} onChange={(diet) => set({ diet })} />
      <AllergyField value={p.allergens} onChange={(allergens) => set({ allergens })} />
      <CityField value={p.city ?? ''} onChange={(city) => set({ city })} />
      <Field label="Delivery address" hint="(optional)">
        <Input name="address" autoComplete="street-address" maxLength={300} value={p.address ?? ''} onChange={(e) => set({ address: e.target.value })} placeholder="Without one: the city centre" />
      </Field>
      <Field label="Usual budget for one order, in ₹" hint="(optional)">
        <Input name="budget" type="number" inputMode="numeric" min={1} max={1000000} step={1} value={budget} onChange={(e) => { setBudget(e.target.value); setSaved(false) }} placeholder="500" />
      </Field>
      <Submit busy={busy} problem={problem}>{busy ? 'Saving…' : button}</Submit>
      <p role="status" className="-mt-4 min-h-6">{saved && 'Saved.'}</p>
    </form>
  )
}

export function SetupPage({ me, onSaved }: { me: Me; onSaved(me: Me): void }) {
  return (
    <main className="mx-auto max-w-xl px-4 xl:max-w-3xl py-10 sm:px-6 sm:py-16">
      <h1 className="text-4xl leading-[1.05] sm:text-5xl">What should Genie know?</h1>
      <p className="mt-3 mb-8 text-lg text-muted-foreground">He keeps to this for every order. You can change it later.</p>
      <ProfileForm me={me} button="Save and start" onSaved={onSaved} />
    </main>
  )
}

export function ProfilePage({ me, onSaved, onLogOut }: { me: Me; onSaved(me: Me): void; onLogOut(): void }) {
  return (
    <>
      <Header onLogOut={onLogOut} />
      <main className="mx-auto max-w-xl px-4 xl:max-w-3xl py-8 sm:px-6 sm:py-12">
        <h1 className="text-4xl leading-[1.05] sm:text-5xl">Your profile</h1>
        <p className="mt-3 mb-8 break-words text-muted-foreground">{me.is_guest ? 'You are trying Genie as a guest, for up to 7 days.' : `${me.name}, ${me.email}`}</p>
        <ProfileForm me={me} button="Save changes" onSaved={onSaved} />
      </main>
    </>
  )
}
