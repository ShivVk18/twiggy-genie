import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { Dialog } from 'radix-ui'
import { ArrowDown, ShoppingBag, SquarePen, Volume2, VolumeX, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { count, rupees } from '../format'
import { BillCard } from '../parts/bill-card'
import { CartPanel } from '../parts/cart-panel'
import { Composer } from '../parts/composer'
import { DeliveryTime } from '../parts/delivery-time'
import { Genie } from '../parts/genie'
import { Header } from '../parts/header'
import { Loader } from '../parts/loader'
import { OrderCard, STATUS_NAMES } from '../parts/order-card'
import { RichText } from '../parts/rich-text'
import { ToolLine } from '../parts/tool-line'
import { MicButton, VoiceBar } from '../parts/voice-bar'
import { canRetry, timeRefused, type Turn } from '../turns'
import type { Me, Order } from '../types'
import { useChat, type Chat } from '../use-chat'
import { useVoice } from '../use-voice'

const EXAMPLES = [
  'Something spicy under ₹300',
  'Do logon ke liye khana, 500 ke andar',
  'A light dinner, no dairy',
  'Dosa within 40 minutes',
]
const PLACEHOLDER = 'What would you like to eat?'
const CHANGE = 'What should change?'

function TurnView({ turn, last, newestOrder, chat, onChange }: { turn: Turn; last: boolean; newestOrder: boolean; chat: Chat; onChange(): void }) {
  const { busy, send, checkBill, feel, setAnnouncement } = chat
  const orderMoved = useCallback((order: Order) => {
    setAnnouncement(`Your order: ${STATUS_NAMES[order.status]}`)
    if (order.status === 'CANCELLED' || order.status === 'SCHEDULE_FAILED') feel('sad')
    if (order.status === 'DELIVERED') feel('happy')
  }, [feel, setAnnouncement])
  const working = last && busy
  const atTime = (text: string, deliverAt: string) => void send(text, { deliverAt })
  return (
    <article aria-label="Message" className="grid gap-3">
      <p className="max-w-[85%] justify-self-end rounded-2xl rounded-br-md bg-primary px-4 py-2.5 break-words whitespace-pre-line text-primary-foreground">
        <span className="sr-only">You: </span>{turn.said}
      </p>
      {turn.parts.map((part, i) => (part.kind === 'tool' ? <ToolLine key={part.id} part={part} /> : (
        <div key={i} data-reply className="max-w-[65ch] text-[1.0625rem]"><RichText text={part.text} /></div>
      )))}
      {working && !turn.parts.some((p) => p.kind === 'tool' && p.ok === null) && turn.parts.at(-1)?.kind !== 'text' && <p className="text-muted-foreground">Genie is thinking…</p>}
      {turn.problem && <p role="alert" className="max-w-[65ch]">{turn.problem.code === 'RATE_LIMITED' ? 'Genie has reached the limit of its AI model. Your message is saved. Wait a minute, then try again.' : turn.problem.message}</p>}
      {turn.cut && <p className="text-muted-foreground">{turn.cut === 'stopped' ? 'Stopped.' : 'Genie was cut off before he finished.'}</p>}
      {last && !busy && canRetry(turn) && <Button variant="outline" className="justify-self-start" onClick={() => void send(turn.said, { confirm: turn.confirm })}>Try again</Button>}
      {turn.bill && (
        <BillCard
          bill={turn.bill}
          busy={busy}
          last={last}
          onYes={(text) => void send(text, { confirm: true })}
          onChange={onChange}
          onAskAgain={() => void send('Show me the bill')}
          onExpired={checkBill}
          onTime={atTime}
        />
      )}
      {last && !busy && timeRefused(turn) && (
        <section aria-label="Delivery time" className="appear on-sand rounded-3xl bg-background p-5 sm:p-6"><DeliveryTime busy={busy} onTime={atTime} /></section>
      )}
      {turn.orderId && (
        <>
          <p className="text-2xl font-medium tracking-tight">{turn.scheduled ? 'Order scheduled' : 'Order placed'}</p>
          <OrderCard id={turn.orderId} live={newestOrder} onChange={orderMoved} />
        </>
      )}
    </article>
  )
}

export function ChatPage({ me, onLogOut }: { me: Me; onLogOut(): void }) {
  const chat = useChat()
  const { turns, loading, busy, notice, draft, cart } = chat
  const [cartOpen, setCartOpen] = useState(false)
  const [placeholder, setPlaceholder] = useState(PLACEHOLDER)
  const [away, setAway] = useState(false)
  const box = useRef<HTMLTextAreaElement>(null)
  const log = useRef<HTMLDivElement>(null)
  const voice = useVoice(chat, useCallback(() => box.current?.focus(), []))
  const atEnd = useRef(true)

  const toEnd = () => {
    atEnd.current = true
    setAway(false)
    log.current!.scrollTop = log.current!.scrollHeight
  }
  // Follow new messages only for someone who is already at the end.
  useLayoutEffect(() => {
    if (atEnd.current) log.current!.scrollTop = turns.length || notice ? log.current!.scrollHeight : 0 // an empty chat starts at its heading
  }, [turns, notice, loading])
  const scrolled = () => {
    const el = log.current!
    atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    setAway(!atEnd.current && turns.length > 0)
  }

  const say = (text: string, typed = true) => {
    toEnd()
    setPlaceholder(PLACEHOLDER)
    void chat.send(text, { typed })
  }
  const mood = voice.step.at === 'listening' ? 'open'
    : voice.step.at === 'reading' ? 'scan'
    : voice.speaking ? 'happy'
    : voice.used && busy && chat.mood === 'open' ? 'scan' // thinking about something spoken
    : chat.mood
  const pieces = cart.items.reduce((n, i) => n + i.quantity, 0)
  const newest = turns.findLast((t) => t.orderId)
  const panel = (
    <CartPanel
      cart={cart}
      problem={chat.cartProblem}
      busy={busy}
      setQuantity={chat.setQuantity}
      onAskForBill={() => { setCartOpen(false); say('Show me the bill', false) }}
    />
  )

  return (
    <div className="flex h-dvh flex-col bg-background">
      <Header onLogOut={onLogOut} crowded={voice.used} genie={<Genie mood={mood} className="w-14" />}>
        {voice.used && (
          <Button variant="ghost" size="icon" className="shrink-0 lg:size-12 lg:rounded-full lg:bg-ivory" aria-pressed={voice.isMuted} aria-label="Mute Genie" onClick={voice.toggleMute}>
            {voice.isMuted ? <VolumeX className="size-5" /> : <Volume2 className="size-5" />}
          </Button>
        )}
        <Button variant="ghost" size="icon" className="shrink-0 lg:size-12 lg:rounded-full lg:bg-ivory" disabled={busy || !turns.length} aria-label="New chat" onClick={() => { voice.hush(); voice.cancel(); chat.startAgain(); box.current?.focus() }}>
          <SquarePen className="size-5" />
        </Button>
        <Dialog.Root open={cartOpen} onOpenChange={setCartOpen}>
          <Dialog.Trigger asChild>
            <Button variant="outline" className="h-11 shrink-0 px-3 lg:hidden" aria-label={pieces ? `Open cart: ${count(pieces, 'item')}, ${rupees(cart.total)}` : 'Open cart: empty'}>
              <ShoppingBag /><span className="tabular-nums">{rupees(cart.total)}</span>
            </Button>
          </Dialog.Trigger>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-40 bg-espresso/60 lg:hidden" />
            <Dialog.Content aria-describedby={undefined} className="on-sand appear fixed inset-x-0 bottom-0 z-50 flex max-h-[85dvh] flex-col rounded-t-3xl bg-background p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] text-foreground lg:hidden">
              <div className="flex items-center justify-between">
                <Dialog.Title className="text-2xl tracking-tight">Your cart</Dialog.Title>
                <Dialog.Close asChild><Button variant="ghost" size="icon" aria-label="Close cart"><X className="size-5" /></Button></Dialog.Close>
              </div>
              {panel}
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      </Header>

      <div className="grid min-h-0 w-full flex-1 lg:grid-cols-[minmax(0,1fr)_23rem]">
        <main className="relative flex min-h-0 min-w-0 flex-col">
          <h1 className="sr-only">Chat with Genie</h1>
          <div ref={log} onScroll={scrolled} tabIndex={0} role="region" aria-label="Messages" className="relative min-h-0 flex-1 overflow-y-auto overscroll-contain px-4 -outline-offset-2 sm:px-6">
            <div className={cn('mx-auto flex min-h-full max-w-3xl flex-col gap-8 py-6 2xl:max-w-4xl', !loading && 'rise')}>
              {loading && <Loader className="my-auto">Opening your chat…</Loader>}
              {!loading && !turns.length && !notice && (
                <div className="my-auto grid gap-6">
                  <div>
                    <h2 className="text-4xl leading-[1.05] sm:text-5xl">{me.is_guest ? 'Hello. What are you craving?' : `Hello ${me.name}. What are you craving?`}</h2>
                    <p className="mt-3 max-w-[48ch] text-lg text-muted-foreground">Say it in one sentence, in English or Hinglish. Nothing is ordered until you say yes.</p>
                  </div>
                  <ul className="grid gap-2 sm:grid-cols-2">
                    {EXAMPLES.map((text) => (
                      <li key={text}><button type="button" disabled={busy} onClick={() => say(text, false)} className="min-h-13 w-full cursor-pointer rounded-xl border border-border px-4 py-3 text-left transition-colors hover:border-primary hover:bg-secondary">{text}</button></li>
                    ))}
                  </ul>
                </div>
              )}
              {turns.map((turn, i) => (
                <TurnView key={turn.id} turn={turn} last={i === turns.length - 1} newestOrder={turn === newest} chat={chat} onChange={() => { setPlaceholder(CHANGE); box.current?.focus() }} />
              ))}
            </div>
          </div>
          <div className="relative px-4 pt-2 pb-[max(1rem,env(safe-area-inset-bottom))] sm:px-6">
            <div className="mx-auto max-w-3xl 2xl:max-w-4xl">
              {away && (
                <Button variant="outline" size="icon" aria-label="Go to the newest message" onClick={toEnd} className="absolute -top-13 left-1/2 -translate-x-1/2 bg-background"><ArrowDown /></Button>
              )}
              {notice && (
                <div role="alert" className="mb-2 flex items-center justify-between gap-3 rounded-xl bg-secondary px-4 py-2.5">
                  <p>{notice.text}</p>
                  {notice.action === 'reload' && <Button size="sm" variant="outline" className="h-11 shrink-0" onClick={() => void chat.load()}>Try again</Button>}
                </div>
              )}
              <VoiceBar voice={voice} />
              <Composer box={box} value={draft} busy={busy} placeholder={placeholder} onChange={(text) => { voice.hush(); voice.clearProblem(); chat.setDraft(text) }} onSend={() => { if (draft.trim()) say(draft) }} onStop={chat.stop}>
                <MicButton voice={voice} busy={busy} />
              </Composer>
            </div>
          </div>
        </main>
        <aside aria-label="Your cart" className="on-sand my-4 mr-4 hidden min-h-0 flex-col rounded-[2rem] bg-background p-6 lg:flex">
          <h2 className="mb-2 text-2xl tracking-tight">Your cart</h2>
          {panel}
        </aside>
      </div>
      {/* The whole reply, once. The streaming text above is not a live region. */}
      <p role="status" aria-live="polite" className="sr-only">{chat.announcement}</p>
    </div>
  )
}
