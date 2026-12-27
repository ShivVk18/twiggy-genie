import { useEffect, useState, type ReactNode } from 'react'
import { Minus, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { cn } from '@/lib/utils'
import { call, explain } from '../api'
import { count, rupees, words } from '../format'
import type { Group, GroupDish, GroupItem, GroupMember } from '../types'
import { useGroup } from '../use-group'
import { GroupBillCard, ShareLink } from './group-host'
import { OrderCard, Steps } from './order-card'
import { DIETS } from './profile-fields'
import { VegMark } from './veg-mark'

type Room = ReturnType<typeof useGroup>
type SetItem = Room['setItem']

export function GroupRoom({ id, header }: { id: string; header: ReactNode }) {
  const room = useGroup(id)
  const { group, connected, problem, gone } = room
  const [tab, setTab] = useState<'menu' | 'cart'>('menu')
  if (gone) return <>{header}<Message title="You are not in this group order now">To come back, ask the host for a link.</Message></>
  if (!group) return <>{header}<p role="status" className="p-6 text-muted-foreground">{connected ? 'Opening…' : 'No connection. Trying again…'}</p></>

  const me = group.members.find((m) => m.is_you)!
  const host = group.members.find((m) => m.is_host)!
  const dishes = group.members.reduce((sum, m) => sum + m.items.reduce((n, i) => n + i.quantity, 0), 0)
  const open = group.status === 'open'
  return (
    <>
      {header}
      <main data-group={group.status} data-total={group.total} className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-10">
        <h1 className="text-3xl leading-[1.05] break-words sm:text-5xl">{group.restaurant.name}</h1>
        <p className="mt-2 break-words text-muted-foreground">{group.you_are_host ? 'Your group order' : `${host.name}’s group order`}. {count(group.members.length, 'person').replace('persons', 'people')}.</p>
        {!connected && <p role="status" className="mt-4 rounded-xl bg-secondary px-4 py-2.5">Connection lost. Reconnecting…</p>}
        {problem && <p role="alert" className="mt-4 rounded-xl bg-secondary px-4 py-2.5 font-medium break-words">{problem}</p>}

        {open ? (
          <>
            {group.you_are_host && <ShareLink group={group} busy={room.busy} act={room.act} />}
            <div role="group" aria-label="Show" className="mt-6 flex gap-1 rounded-xl bg-secondary p-1 lg:hidden">
              {(['menu', 'cart'] as const).map((t) => (
                <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)} className="min-h-11 flex-1 cursor-pointer rounded-lg px-2 font-medium text-muted-foreground aria-pressed:bg-primary aria-pressed:text-primary-foreground">
                  {t === 'menu' ? 'Menu' : `Shared cart (${dishes})`}
                </button>
              ))}
            </div>
            <div className="mt-6 grid gap-10 lg:grid-cols-[1fr_24rem]">
              <div className={cn(tab !== 'menu' && 'max-lg:hidden')}><MenuList group={group} me={me} setItem={room.setItem} /></div>
              <div className={cn('lg:sticky lg:top-6 lg:max-h-[calc(100dvh-3rem)] lg:self-start lg:overflow-y-auto', tab !== 'cart' && 'max-lg:hidden')}><SharedCart room={room} group={group} /></div>
            </div>
          </>
        ) : (
          <div className="mt-6 max-w-2xl"><Closed room={room} group={group} host={host} /></div>
        )}
      </main>
    </>
  )
}

function Message({ title, children }: { title: string; children: ReactNode }) {
  return <main className="mx-auto max-w-xl px-4 py-10 sm:px-6"><h1 className="text-4xl leading-[1.05]">{title}</h1><p className="mt-3 text-lg text-muted-foreground">{children}</p></main>
}

/** Locked, on its way, or over: nobody can add anything now. */
function Closed({ room, group, host }: { room: Room; group: Group; host: GroupMember }) {
  if (group.status === 'locked' && group.you_are_host) return <><GroupBillCard group={group} busy={room.busy} act={room.act} /><CancelGroup room={room} /></>
  return (
    <div className="grid gap-8">
      {group.status === 'locked' && <p role="status" className="rounded-2xl bg-secondary px-4 py-3 break-words">{host.name} locked the cart and is checking the bill. Nothing can change now.</p>}
      {group.status === 'cancelled' && <p role="status" className="text-lg">This group order was cancelled.</p>}
      {group.status === 'expired' && <p role="status" className="text-lg">Time is up: a group order is open for 2 hours. Nothing was ordered.</p>}
      {group.order_id ? <OrderCard id={group.order_id} live /> : group.tracking && (
        <section aria-label="Your order" data-order={group.tracking.status} className="on-dark appear rounded-3xl bg-background p-5 text-foreground sm:p-6">
          <h2 className="text-xl leading-tight tracking-tight">{group.tracking.status === 'CANCELLED' ? 'The order was cancelled' : `${host.name} placed the order`}</h2>
          <Steps status={group.tracking.status} history={group.tracking.history} />
        </section>
      )}
      <People group={group} />
      {group.you_are_host && group.status !== 'locked' && <Button asChild variant="outline" className="justify-self-start"><a href="/group">Start a new group order</a></Button>}
    </div>
  )
}

function MenuList({ group, me, setItem }: { group: Group; me: GroupMember; setItem: SetItem }) {
  const [dishes, setDishes] = useState<GroupDish[] | null>(null)
  const [problem, setProblem] = useState('')
  const [search, setSearch] = useState('')
  useEffect(() => {
    call<{ dishes: GroupDish[] }>(`/api/groups/${group.id}/menu`).then((menu) => setDishes(menu.dishes), (error) => setProblem(explain(error)))
  }, [group.id])
  const shown = dishes?.filter((d) => d.name.toLowerCase().includes(search.trim().toLowerCase()))
  const diet = DIETS.find(([v]) => v === group.your_diet)?.[1] ?? ''
  return (
    <section aria-label="Menu">
      <p className="mb-4 text-[0.9375rem] text-muted-foreground">
        For you: {diet.toLowerCase()}, {group.your_allergens.length ? `no ${group.your_allergens.map(words).join(', no ')}` : 'no allergies'}. Only you see this.
      </p>
      <Input type="search" aria-label="Search the menu" placeholder="Search the menu" value={search} onChange={(e) => setSearch(e.target.value)} />
      {problem && <p role="alert" className="mt-4">{problem}</p>}
      {!dishes && !problem && <p role="status" className="mt-4 text-muted-foreground">Loading…</p>}
      {shown?.length === 0 && <p className="mt-4 text-muted-foreground">No dish with that name.</p>}
      <ul className="mt-2">
        {shown?.map((dish) => {
          const quantity = me.items.find((i) => i.dish_id === dish.id)?.quantity ?? 0
          return (
            <li key={dish.id} data-dish={dish.id} className="flex items-center gap-3 border-b border-border py-3">
              <div className={cn('min-w-0 flex-1', !dish.allowed && 'text-muted-foreground')}>
                <p className="flex items-start gap-2.5"><span className="pt-1"><VegMark type={dish.veg_type} /></span><span className="min-w-0 break-words">{dish.name}</span></p>
                <p className="mt-0.5 pl-6.5 text-[0.9375rem] tabular-nums">{rupees(dish.price)}</p>
                {!dish.allowed && <p className="pl-6.5 text-[0.9375rem]">Not for you. {dish.blocked_reason && `${words(dish.blocked_reason)}.`}</p>}
              </div>
              {dish.allowed && (quantity
                ? <Quantity name={dish.name} value={quantity} onChange={(n) => setItem(me.id, dish, n)} />
                : <Button variant="outline" size="sm" className="h-11 px-5" aria-label={`Add ${dish.name}`} onClick={() => setItem(me.id, dish, 1)}>Add</Button>)}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Quantity({ name, value, onChange }: { name: string; value: number; onChange(n: number): void }) {
  return (
    <div className="flex shrink-0 items-center">
      <Button variant="ghost" size="icon" aria-label={`One less ${name}`} onClick={() => onChange(value - 1)}><Minus /></Button>
      <span className="w-7 text-center tabular-nums"><span className="sr-only">Quantity </span>{value}</span>
      <Button variant="ghost" size="icon" disabled={value >= 50} aria-label={`One more ${name}`} onClick={() => onChange(value + 1)}><Plus /></Button>
    </div>
  )
}

function SharedCart({ room, group }: { room: Room; group: Group }) {
  const { act, busy } = room
  const me = group.members.find((m) => m.is_you)!
  const [leaving, setLeaving] = useState(false)
  return (
    <section aria-label="Shared cart">
      <h2 className="mb-4 text-2xl tracking-tight max-lg:sr-only">Shared cart</h2>
      <People group={group} room={room} />
      {group.you_are_host ? (
        <>
          <Button className="mt-5 w-full" disabled={busy || !group.total} onClick={() => void act('lock')}>Lock the cart and see the bill</Button>
          <CancelGroup room={room} />
        </>
      ) : (
        <div className="mt-5 flex flex-wrap items-center gap-2">
          {leaving ? (
            <>
              <span className="mr-1">Leave, and remove your food?</span>
              <Button size="sm" className="h-11" disabled={busy} onClick={() => void act(`members/${me.id}`, { method: 'DELETE' })}>Yes, leave</Button>
              <Button size="sm" variant="outline" className="h-11" onClick={() => setLeaving(false)}>Stay</Button>
            </>
          ) : <Button size="sm" variant="outline" className="h-11" onClick={() => setLeaving(true)}>Leave the group</Button>}
        </div>
      )}
    </section>
  )
}

function CancelGroup({ room: { act, busy } }: { room: Room }) {
  const [asking, setAsking] = useState(false)
  return (
    <div className="mt-3 flex flex-wrap items-center gap-2">
      {asking ? (
        <>
          <span className="mr-1">Cancel it for everyone?</span>
          <Button size="sm" className="h-11" disabled={busy} onClick={() => void act('cancel')}>Yes, cancel it</Button>
          <Button size="sm" variant="outline" className="h-11" onClick={() => setAsking(false)}>Keep it</Button>
        </>
      ) : <Button size="sm" variant="ghost" className="h-11" onClick={() => setAsking(true)}>Cancel the group order</Button>}
    </div>
  )
}

/** Who has added what. With `room` it can be changed: your own food, or as the host anyone's. */
export function People({ group, room }: { group: Group; room?: Room }) {
  return (
    <>
      <ul className="grid gap-6">
        {group.members.map((m) => (
          <li key={m.id} data-person={m.name}>
            <div className="flex min-h-11 items-center gap-2 border-b border-border">
              <h3 className="min-w-0 flex-1 font-medium break-words">{m.name}{m.is_you && <span className="font-normal text-muted-foreground"> (you)</span>}</h3>
              <span className="tabular-nums">{rupees(m.total)}</span>
              {room && group.you_are_host && !m.is_you && <Button variant="ghost" size="sm" className="h-11" disabled={room.busy} aria-label={`Remove ${m.name} from the group`} onClick={() => void room.act(`members/${m.id}`, { method: 'DELETE' })}>Remove</Button>}
            </div>
            {!m.items.length && <p className="py-2 text-muted-foreground">Nothing yet</p>}
            <ul>{m.items.map((item) => <ItemLine key={item.dish_id} item={item} member={m} group={group} room={room} />)}</ul>
          </li>
        ))}
      </ul>
      <p className="mt-5 flex items-end justify-between"><span className="pb-1">Total</span><span className="text-4xl font-medium tracking-tighter tabular-nums">{rupees(group.total)}</span></p>
    </>
  )
}

function ItemLine({ item, member, group, room }: { item: GroupItem; member: GroupMember; group: Group; room?: Room }) {
  const [writing, setWriting] = useState(false)
  const [note, setNote] = useState('')
  const dish = { id: item.dish_id, name: item.name, price: item.price, veg_type: item.veg_type }
  const set = (quantity: number, text?: string) => room?.setItem(member.id, dish, quantity, text)
  return (
    <li data-dish={item.dish_id} className="py-2">
      <div className="flex items-start gap-2.5">
        <span className="pt-1"><VegMark type={item.veg_type} /></span>
        <span className="min-w-0 flex-1 break-words">{!(room && member.is_you) && `${item.quantity} × `}{item.name}</span>
        <span className="tabular-nums">{rupees(item.line_total)}</span>
        {room && group.you_are_host && !member.is_you && <Button variant="ghost" size="icon" className="-my-2" aria-label={`Remove ${item.name} from ${member.name}`} onClick={() => set(0)}><Trash2 /></Button>}
      </div>
      {item.note && !writing && <p className="pl-6.5 text-[0.9375rem] break-words text-muted-foreground">Note: {item.note}</p>}
      {item.blocked && <p className="pl-6.5 text-[0.9375rem] font-medium break-words">{member.is_you ? 'No longer allowed for you. Please remove it.' : `Blocked for ${member.name}`}</p>}
      {room && member.is_you && (writing ? (
        <form className="mt-2 flex gap-2 pl-6.5" onSubmit={(e) => { e.preventDefault(); set(item.quantity, note.trim()); setWriting(false) }}>
          <Input autoFocus aria-label={`Note for ${item.name}`} placeholder="Less spicy" maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button type="submit" variant="outline">Save</Button>
        </form>
      ) : (
        <div className="flex items-center pl-4">
          <Quantity name={item.name} value={item.quantity} onChange={(n) => set(n)} />
          {!item.blocked && <Button variant="ghost" size="sm" className="ml-auto h-11" aria-label={`${item.note ? 'Change' : 'Add'} note for ${item.name}`} onClick={() => { setNote(item.note ?? ''); setWriting(true) }}>{item.note ? 'Change note' : 'Add note'}</Button>}
        </div>
      ))}
    </li>
  )
}

