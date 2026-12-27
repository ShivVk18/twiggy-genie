import mascot from '@/assets/mascot.webp'
import { useState, type FormEvent } from 'react'
import { Tabs } from 'radix-ui'
import { Input } from '@/components/ui/input'
import { call, explain } from '../api'
import { AllergyField, CityField, DietField, Field, Submit } from '../parts/profile-fields'
import type { Diet, Me } from '../types'

function useForm(onEnter: (me: Me) => void) {
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const send = async (path: string, body: unknown) => {
    setProblem('')
    setBusy(true)
    try {
      onEnter(await call<Me>(path, { method: 'POST', body }))
    } catch (error) {
      setProblem(explain(error))
      setBusy(false)
    }
  }
  return { busy, problem, setProblem, send }
}

function GuestForm({ onEnter }: { onEnter(me: Me): void }) {
  const [diet, setDiet] = useState<Diet | null>(null)
  const [allergens, setAllergens] = useState<string[]>([])
  const [city, setCity] = useState('Bengaluru')
  const { busy, problem, setProblem, send } = useForm(onEnter)
  const start = (e: FormEvent) => {
    e.preventDefault()
    if (!diet) return setProblem('Choose what you eat first.')
    void send('/api/web/guest', { diet, allergens, city })
  }
  return (
    <form onSubmit={start} className="grid gap-6">
      <DietField value={diet} onChange={(d) => { setDiet(d); setProblem('') }} />
      <AllergyField value={allergens} onChange={setAllergens} />
      <CityField value={city} onChange={setCity} />
      <Submit busy={busy} problem={problem}>{busy ? 'Starting…' : 'Start as a guest'}</Submit>
    </form>
  )
}

function AccountForm({ create, onEnter }: { create?: boolean; onEnter(me: Me): void }) {
  const { busy, problem, send } = useForm(onEnter)
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    void send(create ? '/api/web/signup' : '/api/web/login', Object.fromEntries(new FormData(e.currentTarget)))
  }
  return (
    <form onSubmit={submit} className="grid gap-6">
      {create && <Field label="Name"><Input name="name" required maxLength={300} autoComplete="name" /></Field>}
      <Field label="Email"><Input name="email" type="email" required autoComplete="email" /></Field>
      <Field label="Password" hint={create ? '(8 letters or more)' : undefined}>
        <Input name="password" type="password" required minLength={create ? 8 : 1} maxLength={256} autoComplete={create ? 'new-password' : 'current-password'} />
      </Field>
      <Submit busy={busy} problem={problem}>{busy ? 'One moment…' : create ? 'Create account' : 'Log in'}</Submit>
    </form>
  )
}

const TAB = 'min-h-11 flex-1 cursor-pointer whitespace-nowrap rounded-lg px-2 text-[0.9375rem] font-medium text-muted-foreground transition-colors hover:text-foreground data-[state=active]:bg-primary data-[state=active]:text-primary-foreground sm:text-base'

export function SignInPage({ note, onEnter }: { note: string; onEnter(me: Me): void }) {
  return (
    <div className="grid min-h-dvh max-lg:grid-rows-[auto_1fr] lg:grid-cols-2">
      <header className="on-dark flex items-center gap-4 bg-background px-4 py-4 text-foreground sm:px-6 lg:flex-col lg:items-start lg:justify-between lg:p-12">
        <a href="/" className="order-2 rounded-lg text-xl font-medium tracking-tight lg:order-none">Twiggy Genie</a>
        <div className="relative aspect-square w-16 lg:w-full lg:max-w-64 2xl:max-w-96 lg:self-center">
          <div className="absolute inset-[7%] rounded-full bg-disc" />
          <img src={mascot} width={960} height={960} alt="" className="relative size-full" />
        </div>
        <p className="hidden max-w-[36ch] text-lg text-muted-foreground lg:block">He finds the food, shows you the bill, and orders only after your yes.</p>
      </header>
      <main className="mx-auto w-full max-w-xl px-4 py-8 sm:px-6 lg:self-center lg:py-12">
        <h1 className="mb-6 text-4xl leading-[1.05] sm:text-5xl">Tell Genie who’s eating</h1>
        {note && <p role="alert" className="mb-6 rounded-xl bg-secondary px-4 py-2.5">{note}</p>}
        <Tabs.Root defaultValue={location.pathname === '/login' ? 'login' : 'guest'}>
          <Tabs.List aria-label="Ways to start" className="mb-7 flex gap-1 rounded-xl bg-secondary p-1">
            <Tabs.Trigger value="guest" className={TAB}>As a guest</Tabs.Trigger>
            <Tabs.Trigger value="login" className={TAB}>Log in</Tabs.Trigger>
            <Tabs.Trigger value="signup" className={TAB}>Sign up</Tabs.Trigger>
          </Tabs.List>
          <Tabs.Content value="guest" tabIndex={-1}><GuestForm onEnter={onEnter} /></Tabs.Content>
          <Tabs.Content value="login" tabIndex={-1}><AccountForm onEnter={onEnter} /></Tabs.Content>
          <Tabs.Content value="signup" tabIndex={-1}><AccountForm create onEnter={onEnter} /></Tabs.Content>
        </Tabs.Root>
      </main>
    </div>
  )
}
