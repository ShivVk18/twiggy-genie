export { rupees } from '@/lib/menu'

export const words = (name: string) => name.replaceAll('_', ' ')
export const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })
export const day = (iso: string) => new Date(iso).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })
export const seconds = (ms: number) => (ms < 100 ? '<0.1s' : `${(ms / 1000).toFixed(1)}s`)
export const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? '' : 's'}`
