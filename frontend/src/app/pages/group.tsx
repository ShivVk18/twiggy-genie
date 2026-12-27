import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { call, explain } from '../api'
import { groupLink } from '../memory'
import { GroupRoom } from '../parts/group-room'
import { Header } from '../parts/header'
import { AllergyField, DietField, Field, Submit } from '../parts/profile-fields'
import type { Diet, Group, GroupLink, GroupRestaurant, Me } from '../types'

type Place = { at: 'opening' } | { at: 'problem'; text: string } | { at: 'join'; link: GroupLink } | { at: 'create' } | { at: 'room'; id: string }

/** The link is /group#token. A browser never sends what is after #, so the token is in no log. */
const linkToken = () => location.hash.slice(1)
/** Then a reload comes back to this group, also after the order was placed. */
const keepLink = (token: string) => { if (token) history.replaceState(null, '', `/group#${token}`) }

export function GroupPage({ me, onLogOut }: { me: Me | null; onLogOut(): void }) {
  const [place, setPlace] = useState<Place>({ at: 'opening' })

  const open = useCallback(() => {
    const token = linkToken()
    const found = token
      ? call<GroupLink>('/api/groups/open', { method: 'POST', body: { token } })
          .then((link): Place => (link.group_id ? { at: 'room', id: link.group_id } : { at: 'join', link }))
      : call<Group | null>('/api/groups/mine').then((mine): Place => {
          if (!mine) return { at: 'create' }
          keepLink(groupLink.get(mine.id))
          return { at: 'room', id: mine.id }
        })
    found.then(setPlace, (error) => setPlace({ at: 'problem', text: explain(error) }))
  }, [])
  useEffect(() => {
    open()
    const other = () => location.reload() // another link, pasted into this tab
    window.addEventListener('hashchange', other)
    return () => window.removeEventListener('hashchange', other)
  }, [open])

  const created = (token: string, group: Group) => {
    groupLink.set(group.id, token)
    keepLink(token)
    setPlace({ at: 'room', id: group.id })
  }
  if (place.at === 'room') return <GroupRoom id={place.id} header={me ? <Header onLogOut={onLogOut} /> : <PlainHeader />} />
  return (
    <>
      {me ? <Header onLogOut={onLogOut} /> : <PlainHeader />}
      <main className="mx-auto max-w-xl px-4 py-8 xl:max-w-4xl sm:px-6 sm:py-12">
        {place.at === 'opening' && <p role="status" className="text-muted-foreground">Opening…</p>}
        {place.at === 'problem' && (
          <div className="grid justify-items-start gap-5">
            <h1 className="text-4xl leading-[1.05] sm:text-5xl">Group order</h1>
            <p role="alert" className="text-lg">{place.text}</p>
            <Button variant="outline" onClick={open}>Try again</Button>
          </div>
        )}
        {place.at === 'join' && <JoinForm link={place.link} onJoined={(group) => setPlace({ at: 'room', id: group.id })} />}
        {place.at === 'create' && me && <CreateForm me={me} onCreated={created} />}
      </main>
    </>
  )
}

/** For friends, who have no account and so no other pages. */
function PlainHeader() {
  return (
    <header className="border-b border-border bg-background">
      <div className="flex h-18 items-center px-4 sm:px-6 lg:h-21"><a href="/" className="rounded-lg py-2 text-lg font-medium tracking-tight sm:text-xl">Twiggy Genie</a></div>
    </header>
  )
}

function Title({ children, below }: { children: ReactNode; below: ReactNode }) {
  return (
    <>
      <h1 className="text-4xl leading-[1.05] break-words sm:text-5xl">{children}</h1>
      <p className="mt-3 mb-8 text-lg break-words text-muted-foreground">{below}</p>
    </>
  )
}

function JoinForm({ link, onJoined }: { link: GroupLink; onJoined(group: Group): void }) {
  const [name, setName] = useState('')
  const [diet, setDiet] = useState<Diet | null>(null)
  const [allergens, setAllergens] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  const join = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return setProblem('Enter your name first.')
    if (!diet) return setProblem('Choose what you eat first.')
    if (!allergens.length) return setProblem('Tell us about allergies. If you have none, choose None.')
    setProblem('')
    setBusy(true)
    try {
      onJoined(await call<Group>('/api/groups/join', { method: 'POST', body: { token: linkToken(), name, diet, allergens } }))
    } catch (error) {
      setProblem(explain(error))
      setBusy(false)
    }
  }
  return (
    <>
      <Title below={`From ${link.restaurant.name}. Add what you want, and ${link.host_name} orders for everyone.`}>Join {link.host_name}’s order</Title>
      <form onSubmit={join} className="grid gap-7">
        <Field label="Your name"><Input name="name" autoComplete="given-name" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <DietField value={diet} onChange={(d) => { setDiet(d); setProblem('') }} />
        <AllergyField ask value={allergens} onChange={(a) => { setAllergens(a); setProblem('') }} />
        <Submit busy={busy} problem={problem}>{busy ? 'Joining…' : 'Join the order'}</Submit>
      </form>
    </>
  )
}

function CreateForm({ me, onCreated }: { me: Me; onCreated(token: string, group: Group): void }) {
  const [name, setName] = useState(me.is_guest ? '' : me.name.split(' ')[0].slice(0, 40))
  const [all, setAll] = useState<GroupRestaurant[] | null>(null)
  const [chosen, setChosen] = useState('')
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  useEffect(() => {
    call<GroupRestaurant[]>('/api/groups/restaurants').then(setAll, (error) => setProblem(explain(error)))
  }, [])

  const create = async (e: FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return setProblem('Enter your name first.')
    if (!chosen) return setProblem('Choose a restaurant first.')
    setProblem('')
    setBusy(true)
    try {
      const { token, group } = await call<{ token: string; group: Group }>('/api/groups', { method: 'POST', body: { restaurant_id: chosen, name } })
      onCreated(token, group)
    } catch (error) {
      setProblem(explain(error))
      setBusy(false)
    }
  }
  return (
    <>
      <Title below="Choose one restaurant and share the link. Everyone adds their own food, and only you can order.">Order as a group</Title>
      <form onSubmit={create} className="grid gap-7">
        <Field label="Your name" hint="(your friends see this)"><Input name="name" maxLength={40} value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <fieldset>
          <legend className="mb-2 font-medium">Which restaurant?</legend>
          {!all && !problem && <p role="status" className="text-muted-foreground">Loading…</p>}
          {all?.length === 0 && <p>No restaurant near you is open now.</p>}
          <div className="grid max-h-96 overflow-y-auto rounded-2xl border border-border xl:max-h-[32rem] xl:grid-cols-2">
            {all?.map((r) => (
              <label key={r.id} className="flex min-h-14 cursor-pointer items-center gap-3 border-b border-border px-4 py-2.5 last:border-b-0 xl:[&:nth-last-child(2):nth-child(odd)]:border-b-0 has-checked:bg-secondary">
                <input type="radio" name="restaurant" value={r.id} checked={chosen === r.id} onChange={() => setChosen(r.id)} className="size-5 shrink-0 accent-primary" />
                <span className="min-w-0 flex-1"><span className="block font-medium break-words">{r.name}</span><span className="block text-[0.9375rem] text-muted-foreground">{r.cuisine}</span></span>
                <span className="text-[0.9375rem] tabular-nums">{r.rating.toFixed(1)}<span className="sr-only"> out of 5</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <Submit busy={busy} problem={problem}>{busy ? 'Creating…' : 'Create the group'}</Submit>
      </form>
    </>
  )
}
