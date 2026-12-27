import { useCallback, useEffect, useRef, useState } from 'react'
import type { Mood } from '@/mascot/face'
import { takeRequest } from '@/lib/handoff'
import { ApiError, call, explain, request } from './api'
import { rupees } from './format'
import { chatId, draft as savedDraft } from './memory'
import { readEvents } from './sse'
import { apply, billIs, fromSaved, moveBills, newTurn, replyText, type Turn } from './turns'
import type { ChatEvent, SavedChat } from './types'
import { useCart } from './use-cart'
import { ORDERS_CHANGED } from './use-order'

/** The server sends something every 15 seconds, so this much silence means the line is dead. */
const SILENCE_MS = 45_000
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms))

export interface Notice {
  text: string
  /** What to offer next to it. */
  action?: 'reload'
}

export function useChat() {
  const [turns, setTurns] = useState<Turn[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [draft, setDraftState] = useState(savedDraft.get)
  const [announcement, setAnnouncement] = useState('')
  /** The latest answer, a new object each time, for reading it aloud. */
  const [reply, setReply] = useState<{ id: number } | null>(null)
  const [flash, setFlash] = useState<Mood | null>(null)

  const now = useRef<Turn[]>([]) // the same as turns, readable between renders
  const working = useRef(false)
  const abort = useRef<AbortController | null>(null)
  const stopped = useRef(false)
  const opening = useRef<Promise<unknown>>(null) // the latest load
  const flashTimer = useRef(0)

  const update = useCallback((change: (turns: Turn[]) => Turn[]) => {
    now.current = change(now.current)
    setTurns(now.current)
  }, [])
  const { show: showCart, refresh: refreshCart, saved: cartSaved, clear: clearCart, ...cart } = useCart(
    useCallback(() => update((t) => moveBills(t, ['open'], 'changed')), [update]),
  )

  const setDraft = useCallback((text: string) => {
    savedDraft.set(text)
    setDraftState(text)
    setFlash(null)
  }, [])
  const feel = useCallback((mood: Mood) => {
    clearTimeout(flashTimer.current)
    setFlash(mood)
    flashTimer.current = window.setTimeout(() => setFlash(null), 6000)
  }, [])

  /** Read the saved chat, waiting for the server to finish what it was in the middle of. */
  const readSaved = useCallback(async (): Promise<Turn[]> => {
    const id = chatId.get()
    if (!id) return []
    for (let tries = 0; ; tries++) {
      const chat = await call<SavedChat>(`/api/chat/${id}`)
      if (!chat.busy || tries === 20) return fromSaved(chat)
      await wait(300)
    }
  }, [])

  const readAll = useCallback(async () => {
    setNotice(null)
    try {
      const [saved] = await Promise.all([
        readSaved().catch((error) => {
          if (!(error instanceof ApiError && error.status === 404)) throw error
          chatId.set('') // it belongs to whoever used this browser before
          return []
        }),
        refreshCart(),
      ])
      update(() => saved)
      return true
    } catch (error) {
      setNotice({ text: explain(error), action: 'reload' })
      return false
    } finally {
      setLoading(false)
    }
  }, [readSaved, refreshCart, update])
  const load = useCallback(() => {
    const done = readAll()
    opening.current = done
    return done
  }, [readAll])

  /** Follow one answer to its end. Returns whether it got there. */
  const follow = useCallback(async (response: Response, control: AbortController) => {
    let timer = 0
    const alive = () => {
      clearTimeout(timer)
      timer = window.setTimeout(() => control.abort(), SILENCE_MS)
    }
    alive()
    let lastSearch: number | null = null
    try {
      for await (const event of readEvents(response.body!, alive) as AsyncGenerator<ChatEvent>) {
        update((t) => apply(t, event))
        if (event.event === 'cart' || (event.event === 'preview' && !event.data.replaces_order_id)) showCart(event.data)
        if (event.event === 'order_placed') {
          if (!event.data.replaced_order_id) clearCart() // a new time does not use the cart
          window.dispatchEvent(new Event(ORDERS_CHANGED))
          feel('heart')
        }
        if (event.event === 'tool_end' && event.data.ok) {
          if (event.data.tool === 'search_restaurants') lastSearch = Number(event.data.result?.total_dishes)
          if (event.data.tool === 'cancel_order') {
            feel('sad')
            window.dispatchEvent(new Event(ORDERS_CHANGED))
          }
        }
        if (event.event === 'done') {
          if (lastSearch === 0) feel('sad')
          if (event.data.reply_id) setReply({ id: event.data.reply_id })
          return true
        }
      }
      return false
    } finally {
      clearTimeout(timer)
    }
  }, [clearCart, feel, showCart, update])

  const announce = useCallback(() => {
    const turn = now.current.at(-1)
    if (!turn) return
    const bill = turn.bill?.status === 'open' ? `Bill ready: ${rupees(turn.bill.kind === 'first' ? turn.bill.preview.total : turn.bill.total)}. ` : ''
    setAnnouncement(`${turn.orderId ? (turn.scheduled ? 'Order scheduled. ' : 'Order placed. ') : bill}Genie: ${turn.problem?.message ?? replyText(turn)}`)
  }, [])

  const send = useCallback(async (said: string, { confirm = false, typed = false, spoken = false, deliverAt = '' } = {}) => {
    const text = said.trim()
    if (!text || working.current) return
    working.current = true // at once, so a double click sends one message
    stopped.current = false
    setBusy(true)
    setNotice(null)
    setFlash(null)
    setAnnouncement('')
    const control = (abort.current = new AbortController())
    if (typed) setDraftState('') // still in storage until the server has the message
    await opening.current // it replaces every turn, so it would wipe this one
    const before = now.current
    update((t) => [...(confirm ? moveBills(t, ['open'], 'answered') : t), newTurn(crypto.randomUUID(), text, confirm)])

    let accepted = false
    try {
      await cartSaved()
      const response = await request('/api/chat', {
        method: 'POST',
        signal: control.signal,
        body: { message: text, confirm, ...(deliverAt ? { deliver_at: deliverAt } : {}), ...(chatId.get() ? { conversation_id: chatId.get() } : {}) },
      })
      accepted = true
      if (typed) savedDraft.set('')
      chatId.set(response.headers.get('X-Conversation-Id') ?? chatId.get())
      if (!(await follow(response, control))) throw new Error('the stream ended early')
      announce()
    } catch (error) {
      if (!accepted) {
        // Nothing was sent, so nothing may look sent. Give the text back.
        update(() => before)
        if (typed || spoken) setDraftState((typing) => { const all = [text, typing].filter(Boolean).join('\n'); savedDraft.set(all); return all })
        if (error instanceof ApiError && error.status === 404) {
          chatId.set('')
          update(() => [])
          setNotice({ text: 'That chat is gone, so this is a new one. Send your message again.' })
        } else if (!stopped.current) setNotice({ text: explain(error) })
      } else {
        const partial = now.current.at(-1)!
        // What is saved is the truth: a tool may have finished after the line was cut.
        if (await load()) {
          update((all) => {
            const last = all.at(-1)
            if (!last) return all
            const said = partial.parts.at(-1)
            const parts = last.parts.at(-1)?.kind !== 'text' && said?.kind === 'text' ? [...last.parts, said] : last.parts
            const cut = last.orderId || last.parts.at(-1)?.kind === 'text' ? undefined : stopped.current ? 'stopped' : 'lost'
            return [...all.slice(0, -1), { ...last, parts, cut }]
          })
        } else update((all) => [...all.slice(0, -1), { ...all.at(-1)!, cut: stopped.current ? 'stopped' : 'lost' }])
        setAnnouncement(stopped.current ? 'Stopped.' : 'The connection dropped before Genie finished.')
      }
    } finally {
      working.current = false
      abort.current = null
      setBusy(false)
    }
  }, [announce, cartSaved, follow, load, update])

  const stop = useCallback(() => {
    stopped.current = true
    abort.current?.abort()
  }, [])

  const startAgain = useCallback(() => {
    if (working.current) return
    chatId.set('')
    update(() => [])
    setNotice(null)
    setFlash(null)
  }, [update])

  /** Ask the server, because this computer's clock may be wrong. */
  const checkBill = useCallback(async () => {
    if (working.current || !chatId.get()) return
    const chat = await call<SavedChat>(`/api/chat/${chatId.get()}`).catch(() => null)
    if (chat && !working.current) update((t) => billIs(t, chat.bill))
  }, [update])

  const begun = useRef(false)
  useEffect(() => {
    if (begun.current) return
    begun.current = true
    const asked = takeRequest()
    if (asked) chatId.set('') // a new request gets a new chat, so it cannot answer an old question
    void load().then((ok) => {
      if (!asked) return
      if (ok) void send(asked, { typed: true })
      else setDraft(asked)
    })
  }, [load, send, setDraft])

  // The cart may have changed in another tab or through another assistant.
  useEffect(() => {
    const back = () => {
      if (document.visibilityState !== 'visible' || working.current) return
      void cartSaved().then(() => { if (!working.current) { refreshCart().catch(() => {}); void checkBill() } })
    }
    document.addEventListener('visibilitychange', back)
    return () => document.removeEventListener('visibilitychange', back)
  }, [cartSaved, checkBill, refreshCart])
  useEffect(() => () => clearTimeout(flashTimer.current), [])

  const running = busy && turns.at(-1)?.parts.some((p) => p.kind === 'tool' && p.ok === null)
  const mood: Mood = running ? 'scan' : flash ?? (busy || draft ? 'open' : 'happy')

  return {
    turns, loading, busy, notice, draft, reply, announcement, mood, cart: cart.cart, cartProblem: cart.problem,
    setQuantity: cart.setQuantity, setDraft, setNotice, setAnnouncement, send, stop, startAgain, load, checkBill, feel,
  }
}
export type Chat = ReturnType<typeof useChat>
