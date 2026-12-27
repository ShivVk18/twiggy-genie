export { rupees } from '@/lib/menu'

export const words = (name: string) => name.replaceAll('_', ' ')
/** Always India's time, like the server's own words, wherever the visitor is. */
const IST = { timeZone: 'Asia/Kolkata' } as const
export const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', ...IST })
export const day = (iso: string) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', ...IST })
export const seconds = (ms: number) => (ms < 100 ? '<0.1s' : `${(ms / 1000).toFixed(1)}s`)
export const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? '' : 's'}`

const INDIA_MS = 5.5 * 60 * 60 * 1000
/** A moment as a datetime-local input shows it, in India's time wherever the visitor is. */
export const indiaInput = (iso: string, laterMinutes = 0) =>
  new Date(Date.parse(iso) + INDIA_MS + laterMinutes * 60_000).toISOString().slice(0, 16)
/** "2026-12-28T20:00" as "28 December 2026 at 8:00 pm". */
export const sayInput = (value: string) => {
  const at = new Date(`${value}Z`)
  const date = at.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
  const hour = at.getUTCHours()
  return `${date} at ${hour % 12 || 12}:${String(at.getUTCMinutes()).padStart(2, '0')} ${hour < 12 ? 'am' : 'pm'}`
}
