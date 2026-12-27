/**
 * The chat as a list of turns: what the user said, and everything Genie did about it.
 *
 * Only plain functions, so that live events and a saved chat are built up by the same code and look
 * the same after a reload.
 */
import type { ChatEvent, Preview, SavedChat } from './types'

export interface ToolPart {
  kind: 'tool'
  id: string
  tool: string
  summary: string
  input: Record<string, unknown>
  result: Record<string, unknown> | null
  /** null while it runs */
  ok: boolean | null
  code: string | null
  ms: number | null
}
export type Part = { kind: 'text'; text: string } | ToolPart

/** open: a yes places it. answered: the user said yes. old: a newer bill or a refusal replaced it. */
export type BillStatus = 'open' | 'changed' | 'expired' | 'answered' | 'old'
export type Bill =
  | { kind: 'first'; status: BillStatus; preview: Preview }
  | { kind: 'second'; status: BillStatus; total: number }

export interface Turn {
  id: string
  said: string
  confirm: boolean
  parts: Part[]
  bill?: Bill
  orderId?: string
  /** The order waits for its time, so "Order placed" would be wrong. */
  scheduled?: boolean
  problem?: { code: string; message: string }
  /** Genie did not finish. stopped: by the user. */
  cut?: 'stopped' | 'lost'
}

const PREVIEWS = new Set(['preview_order', 'preview_new_time'])
const CHANGES_CART = new Set(['add_to_cart', 'update_cart_item', 'clear_cart'])

export const newTurn = (id: string, said: string, confirm = false): Turn => ({ id, said, confirm, parts: [] })

/** Change the status of every bill that has one of the statuses in `from`. */
export function moveBills(turns: Turn[], from: BillStatus[], to: BillStatus): Turn[] {
  return turns.map((t) => (t.bill && from.includes(t.bill.status) ? { ...t, bill: { ...t.bill, status: to } } : t))
}

/** Set the status of the last bill only. The ones before it can never be used again. */
function moveLastBill(turns: Turn[], change: (now: BillStatus) => BillStatus): Turn[] {
  const at = turns.findLastIndex((t) => t.bill)
  return turns.map((t, i) => (i === at ? { ...t, bill: { ...t.bill!, status: change(t.bill!.status) } } : t))
}

/** After an answer the server says whether a yes would still place something. */
export const settle = (turns: Turn[], awaiting: boolean) =>
  moveLastBill(turns, (now) => {
    if (awaiting) return now === 'answered' ? 'open' : now
    return now === 'open' ? 'old' : now
  })

export const billIs = (turns: Turn[], server: SavedChat['bill']) =>
  moveLastBill(turns, (now) => server ?? (now === 'open' ? 'old' : now))

export function apply(turns: Turn[], { event, data }: ChatEvent): Turn[] {
  const last = turns.at(-1)
  if (!last) return turns
  const change = (more: Partial<Turn>, all = turns) => [...all.slice(0, -1), { ...all.at(-1)!, ...more }]
  switch (event) {
    case 'text': {
      const before = last.parts.at(-1)
      if (before?.kind === 'text') return change({ parts: [...last.parts.slice(0, -1), { kind: 'text', text: before.text + data.text }] })
      const text = data.text.trimStart()
      return text ? change({ parts: [...last.parts, { kind: 'text', text }] }) : turns
    }
    case 'tool_start':
      return change({ parts: [...last.parts, { kind: 'tool', ...data, result: null, ok: null, code: null, ms: null }] })
    case 'tool_end': {
      const done = change({ parts: last.parts.map((p) => (p.kind === 'tool' && p.id === data.id ? { ...p, ...data } : p)) })
      if (data.ok && CHANGES_CART.has(data.tool)) return moveBills(done, ['open'], 'changed')
      if (data.ok && data.tool === 'place_order' && data.result?.placed === false) {
        const rest = moveBills(done, ['open'], 'answered')
        return change({ bill: { kind: 'second', status: 'open', total: Number(data.result.total) } }, rest)
      }
      return done
    }
    case 'preview':
      return change({ bill: { kind: 'first', status: 'open', preview: data } }, moveBills(turns, ['open'], 'old'))
    case 'order_placed':
      return change({ orderId: data.order_id, scheduled: data.status === 'SCHEDULED' }, moveBills(turns, ['open'], 'answered'))
    case 'error':
      return change({ problem: data })
    case 'done':
      return settle(turns, data.awaiting_confirmation)
    default:
      return turns
  }
}

/** Build the turns of a saved chat, by playing its messages as if they arrived now. */
export function fromSaved(chat: SavedChat): Turn[] {
  let turns: Turn[] = []
  for (const m of chat.messages) {
    if (m.role === 'user') {
      turns = [...turns, newTurn(`m${m.id}`, m.content)]
    } else if (m.role === 'assistant') {
      const again = turns.at(-1)?.parts.at(-1)?.kind === 'text'
      turns = apply(turns, { event: 'text', data: { text: (again ? '\n\n' : '') + m.content } })
    } else if (m.input && m.ok !== null) {
      // Without an input it was refused before it ran, which was not shown the first time either.
      const call = { id: `m${m.id}`, tool: m.tool!, summary: m.content }
      turns = apply(turns, { event: 'tool_start', data: { ...call, input: m.input } })
      turns = apply(turns, { event: 'tool_end', data: { ...call, ok: m.ok, code: m.code, result: m.result, ms: m.ms ?? 0 } })
      if (m.ok && PREVIEWS.has(m.tool!)) turns = apply(turns, { event: 'preview', data: m.result as unknown as Preview })
      if (m.ok && m.tool === 'place_order' && m.result?.placed) {
        turns = apply(turns, { event: 'order_placed', data: {
          order_id: String(m.result.order_id),
          total: Number(m.result.total),
          status: m.result.status === 'SCHEDULED' ? 'SCHEDULED' : 'PLACED',
          replaced_order_id: m.result.replaced_order_id ? String(m.result.replaced_order_id) : null,
        } })
      }
    }
  }
  const last = turns.at(-1)
  if (last && last.parts.at(-1)?.kind !== 'text') turns = [...turns.slice(0, -1), { ...last, cut: 'lost' }]
  return billIs(turns, chat.bill)
}

export const replyText = (turn: Turn) =>
  turn.parts.flatMap((p) => (p.kind === 'text' ? [p.text] : [])).join('\n\n')

/** The time that was asked for cannot be used, and there is no bill to choose another one on. */
export const timeRefused = (turn: Turn) =>
  !turn.bill && !turn.orderId && turn.parts.findLast((p) => p.kind === 'tool' && p.tool === 'preview_order' && p.ok === false && !!p.code?.startsWith('SCHEDULE_')) !== undefined

/** Repeating is safe only when nothing new was shown or ordered that a yes could now mean. */
export const canRetry = (turn: Turn) => !!(turn.problem || turn.cut) && !turn.bill && !turn.orderId
