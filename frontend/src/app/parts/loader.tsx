import type { ReactNode } from 'react'
import { LoaderCircle } from 'lucide-react'
import { cn } from '@/lib/utils'

/**
 * The covered dish of the logo: its lid lifts and steam comes out. Its styles are in app.html.
 *
 * app.html has a copy of this drawing over the whole page, there before any script has arrived.
 */
export function Loader({ page, className, children }: { page?: boolean; className?: string; children: ReactNode }) {
  return (
    <div role="status" className={cn('loader', page ? 'loader-page' : 'py-10', className)}>
      <svg className="cloche" viewBox="0 0 120 112" width="120" height="112" aria-hidden="true">
        <g className="cloche-steam"><path d="M44 66q-7-9 0-18t0-18" /><path d="M60 62q-7-9 0-18t0-18" /><path d="M76 66q-7-9 0-18t0-18" /></g>
        <path className="cloche-food" d="M34 88a26 17 0 0 1 52 0z" />
        <g className="cloche-lid"><circle cx="60" cy="43" r="5" /><path d="M20 88a40 40 0 0 1 80 0z" /><path className="cloche-shine" d="M33 79a28 28 0 0 1 17-19" /></g>
        <rect className="cloche-plate" x="10" y="91" width="100" height="7" rx="3.5" />
      </svg>
      <p>{children}</p>
    </div>
  )
}

const first = () => document.getElementById('loader')
export const isFirstLoaderThere = () => !!first()

/** The page is drawn under it by now, so it fades into the page instead of jumping to it. */
export function hideFirstLoader() {
  const el = first()
  if (!el) return
  el.removeAttribute('id')
  const seen = Number(getComputedStyle(el).opacity)
  if (!seen || matchMedia('(prefers-reduced-motion: reduce)').matches) return el.remove()
  el.style.pointerEvents = 'none'
  el.animate({ opacity: [seen, 0] }, { duration: 380, easing: 'ease-out', fill: 'forwards' }).finished.finally(() => el.remove())
}

/** For a button that is at work. */
export const Spinner = () => <LoaderCircle aria-hidden="true" className="animate-spin" />
