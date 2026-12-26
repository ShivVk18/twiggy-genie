import { useSyncExternalStore } from 'react'

/** The few values the engine shares with React. Everything per-frame stays out of React. */
let state = { stop: 0, section: 0 }
const subs = new Set<() => void>()

export function publish(next: Partial<typeof state>) {
  const merged = { ...state, ...next }
  if (merged.stop === state.stop && merged.section === state.section) return
  state = merged
  subs.forEach((f) => f())
}
export function useMascot() {
  return useSyncExternalStore((f) => (subs.add(f), () => subs.delete(f)), () => state)
}
