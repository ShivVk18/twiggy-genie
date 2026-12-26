import { useCallback, useEffect, useRef, useState } from 'react'
import { motion } from 'motion/react'
import { Check, Plus } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Section, Split } from '@/components/section'
import { useCart } from '@/lib/cart'
import { rupees, SPICE, type Dish } from '@/lib/menu'
import { isUnclear, merge, parse, search, type Request } from '@/lib/parse'
import { setMood } from '@/mascot/engine'

type Msg =
  | { who: 'you' | 'genie'; text: string }
  | { who: 'tool'; args: string; found: number | null }
  | { who: 'dishes'; dishes: Dish[] }

const TRIES = ['Spicy veg under 300, no peanuts', '250 ke andar kuch teekha, doodh se allergy hai', 'I’m hungry']

const toArgs = (r: Request) => {
  const a: Record<string, unknown> = {}
  if (r.food) a.query = r.food
  if (r.budget) a.max_price = r.budget
  if (r.minutes) a.max_minutes = r.minutes
  if (r.spice) a.spice = r.spice
  if (r.diet && r.diet !== 'any') a.diet = r.diet
  if (r.allergies.length) a.exclude_allergens = r.allergies
  return JSON.stringify(a, null, 1).replace(/\n\s*/g, ' ')
}

function explain(r: Request) {
  const bits = [r.food, r.budget && `under ${rupees(r.budget)}`, r.minutes && `within ${r.minutes} minutes`, r.spice, r.diet !== 'any' && r.diet].filter(Boolean)
  return `Nothing on the sample menu fits ${bits.join(', ') || 'that'}.${r.allergies.length ? ` I kept ${r.allergies.join(' and ')} out, and I won’t relax that.` : ''} Try a higher budget or more time.`
}

export function Ask({ request }: { request: { text: string; n: number } | null }) {
  const [msgs, setMsgs] = useState<Msg[]>([
    { who: 'genie', text: 'Tell me what you feel like. Budget, time, spice, diet, allergies: English or Hinglish, all in one go.' },
  ])
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<Request | null>(null)
  const run = useRef(0)
  const log = useRef<HTMLDivElement>(null)
  const { items, change } = useCart()

  const send = useCallback(async (raw: string) => {
    const said = raw.trim()
    if (!said) return
    const id = ++run.current
    const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))
    const stale = () => id !== run.current
    setBusy(true)
    setText('')
    setMsgs((m) => [...m, { who: 'you', text: said }])
    const now = parse(said)
    const req = pending.current ? merge(pending.current, now) : now
    setMood('scan', 1500)
    await wait(450)
    if (stale()) return
    if (!pending.current && isUnclear(req)) {
      pending.current = req
      setMood('open', 2500)
      setMsgs((m) => [...m, { who: 'genie', text: 'One question: veg or non-veg, and roughly what budget?' }])
      setBusy(false)
      return
    }
    pending.current = null
    setMsgs((m) => [...m, { who: 'tool', args: toArgs(req), found: null }])
    await wait(850)
    if (stale()) return
    const found = search(req)
    setMsgs((m) => [
      ...m.slice(0, -1),
      { who: 'tool', args: toArgs(req), found: found.length },
      ...(found.length
        ? [
            { who: 'genie', text: `${found.length === 1 ? 'This one fits' : 'These fit, fastest first'}.${req.allergies.length ? ` No ${req.allergies.join(', no ')}.` : ''}` } as Msg,
            { who: 'dishes', dishes: found.slice(0, 3) } as Msg,
          ]
        : [{ who: 'genie', text: explain(req) } as Msg]),
    ])
    setMood(found.length ? 'happy' : 'open', 2600)
    setBusy(false)
  }, [])

  const handled = useRef(0)
  useEffect(() => {
    if (!request || request.n === handled.current) return
    handled.current = request.n
    pending.current = null
    void send(request.text)
  }, [request, send])
  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight, behavior: 'smooth' })
  }, [msgs])

  return (
    <Section id="ask" tone="ivory" glyph="chat" mood="open">
      <Split id="ask" title="Ask like you’d ask a friend" text="One sentence is enough. He asks back only when he has to.">
        <div className="flex h-[min(38rem,76svh)] min-h-[27rem] flex-col rounded-3xl bg-secondary p-3 sm:p-5">
          <div ref={log} data-lenis-prevent role="log" aria-label="Chat with Twiggy Genie" tabIndex={0} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto rounded-xl p-1">
            {msgs.map((m, i) => (
              <motion.div key={i} initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }} className="flex shrink-0 flex-col">
                {m.who === 'you' && <p className="max-w-[85%] self-end rounded-2xl rounded-br-md bg-primary px-4 py-2.5 break-words text-primary-foreground">{m.text}</p>}
                {m.who === 'genie' && <p className="max-w-[90%] rounded-2xl rounded-bl-md bg-background px-4 py-2.5">{m.text}</p>}
                {m.who === 'tool' && (
                  <div className="on-dark rounded-2xl bg-background px-4 py-3 text-[0.9375rem] text-foreground">
                    <code className="block font-mono text-sm break-words">search_restaurants({m.args})</code>
                    <span className="mt-1.5 block text-muted-foreground">{m.found === null ? 'Searching the sample menu…' : `${m.found} of 12 sample dishes match`}</span>
                  </div>
                )}
                {m.who === 'dishes' && (
                  <ul className="divide-y divide-border rounded-2xl bg-background px-4">
                    {m.dishes.map((d) => (
                      <li key={d.id} className="flex items-center gap-3 py-3">
                        <div className="min-w-0 flex-1">
                          <p className="font-medium">{d.name}</p>
                          <p className="text-[0.9375rem] text-muted-foreground">{rupees(d.price)}, {d.mins} min, {SPICE[d.spice].toLowerCase()}</p>
                        </div>
                        <Button variant="outline" size="sm" className="h-11" aria-label={`Add ${d.name} to the bill${items[d.id] ? `, ${items[d.id]} added` : ''}`} onClick={() => change(d.id, 1)}>
                          {items[d.id] ? <><Check />{items[d.id]} on bill</> : <><Plus />Add</>}
                        </Button>
                      </li>
                    ))}
                  </ul>
                )}
              </motion.div>
            ))}
            {msgs.length === 1 && (
              <div className="mt-auto flex flex-col items-start gap-2 p-1">
                <p className="text-muted-foreground">Try one of these</p>
                {TRIES.map((t) => (
                  <button key={t} type="button" onClick={() => send(t)} className="min-h-12 cursor-pointer rounded-xl border border-border bg-background px-4 py-2.5 text-left transition-colors hover:border-primary">
                    {t}
                  </button>
                ))}
              </div>
            )}
          </div>
          <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (!busy) void send(text) }}>
            <Input name="message" autoComplete="off" maxLength={200} aria-label="Your food request" value={text} onChange={(e) => setText(e.target.value)} placeholder="Type a request" className="bg-background" />
            <Button type="submit" disabled={busy}>Send</Button>
          </form>
        </div>
        <p className="mt-3 text-[0.9375rem] text-muted-foreground">Sample menu. Dishes, kitchens and prices are made up.</p>
      </Split>
    </Section>
  )
}
