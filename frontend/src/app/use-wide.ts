import { useSyncExternalStore } from 'react'

const query = matchMedia('(min-width: 64rem)')
const listen = (tell: () => void) => {
  query.addEventListener('change', tell)
  return () => query.removeEventListener('change', tell)
}
/** Tailwind's lg. In code, because the mascot must be drawn once and not once for each layout. */
export const useWide = () => useSyncExternalStore(listen, () => query.matches)
