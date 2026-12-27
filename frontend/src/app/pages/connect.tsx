import { useCallback, useEffect, useState } from 'react'
import { Trash2 } from 'lucide-react'
import { ConnectGuide } from '@/components/connect-guide'
import { Button } from '@/components/ui/button'
import { call, explain } from '../api'
import { day } from '../format'
import { Header } from '../parts/header'
import { Spinner } from '../parts/loader'
import type { Me, TokenInfo } from '../types'

const ASKS = ['Find me a spicy veg dinner under ₹300', 'Order one idli sambar for tomorrow at 8 pm', 'Where is my order?']

export function ConnectPage({ me, onLogOut }: { me: Me; onLogOut(): void }) {
  const [tokens, setTokens] = useState<TokenInfo[]>([])
  const [made, setMade] = useState<{ id: string; token: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')

  const load = useCallback(() => call<TokenInfo[]>('/api/me/tokens').then((all) => setTokens(all.filter((t) => t.kind === 'mcp'))), [])
  useEffect(() => { load().catch((error) => setProblem(explain(error))) }, [load])
  const run = async (work: () => Promise<void>) => {
    setProblem('')
    setBusy(true)
    try {
      await work()
      await load()
    } catch (error) {
      setProblem(explain(error))
    } finally {
      setBusy(false)
    }
  }
  const create = () => run(async () => setMade(await call('/api/me/tokens', { method: 'POST', body: { name: 'My assistant' } })))
  const remove = (id: string) => run(async () => {
    await call(`/api/me/tokens/${id}`, { method: 'DELETE' })
    if (made?.id === id) setMade(null)
  })

  return (
    <>
      <Header onLogOut={onLogOut} />
      <main className="mx-auto grid max-w-4xl gap-10 px-4 py-8 sm:px-6 sm:py-12 xl:max-w-[90rem] xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] xl:gap-x-16 xl:px-10">
        <div className="grid min-w-0 content-start gap-10">
          <div>
            <h1 className="text-4xl leading-[1.05] sm:text-5xl">Use Genie in your own assistant</h1>
            <p className="mt-3 max-w-[60ch] text-lg text-muted-foreground">Twiggy Genie is an MCP server. Once it is connected, your assistant can search, fill your cart, show the bill, and order after your yes. Your diet and allergies are checked here every time.</p>
          </div>
          {problem && <p role="alert" className="rounded-2xl bg-secondary px-4 py-3">{problem}</p>}
          <section aria-labelledby="step-1">
            <h2 id="step-1" className="text-2xl tracking-tight">1. Make a token</h2>
            <p className="mt-1 mb-4 max-w-[60ch] text-muted-foreground">It lets an assistant order food as you, so treat it like a password. {me.is_guest && 'You are a guest, and nobody can log in to a guest again later. Sign up first if you want to keep your orders.'}</p>
            {made ? <p role="status" className="rounded-2xl bg-secondary px-4 py-3">Your token is filled in at step 2. Copy it now, because it is shown only once.</p>
              : <Button disabled={busy} onClick={() => void create()}>{busy ? <><Spinner />One moment…</> : 'Make a token'}</Button>}
          </section>
        </div>
        <div className="grid min-w-0 content-start gap-10">
          <section aria-labelledby="step-2" className="min-w-0">
            <h2 id="step-2" className="mb-4 text-2xl tracking-tight">2. Add it to your assistant</h2>
            <ConnectGuide token={made?.token ?? 'YOUR_TOKEN'} />
          </section>
          <section aria-labelledby="step-3">
            <h2 id="step-3" className="mb-4 text-2xl tracking-tight">3. Ask for food</h2>
            <ul className="grid gap-2 sm:grid-cols-3">{ASKS.map((text) => <li key={text} className="rounded-2xl bg-secondary px-4 py-3">“{text}”</li>)}</ul>
          </section>
        </div>
        {tokens.length > 0 && (
          <section aria-labelledby="tokens" className="min-w-0 xl:col-span-2">
            <h2 id="tokens" className="mb-2 text-2xl tracking-tight">Your tokens</h2>
            <ul className="reveal grid gap-x-8 md:grid-cols-2 2xl:grid-cols-3">
              {tokens.map((t) => (
                <li key={t.id} className="flex items-center gap-3 border-t border-border py-3">
                  <span className="min-w-0 flex-1"><span className="block font-medium break-words">{t.name}</span><span className="block text-[0.9375rem] text-muted-foreground">Made {day(t.created_at)}. Works until {day(t.expires_at)}.</span></span>
                  <Button variant="ghost" size="icon" disabled={busy} aria-label={`Delete the token made ${day(t.created_at)}`} onClick={() => void remove(t.id)}><Trash2 /></Button>
                </li>
              ))}
            </ul>
          </section>
        )}
      </main>
    </>
  )
}
