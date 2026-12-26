import type { ReactNode } from 'react'
import type { Glyph, Mood } from '@/mascot/face'
import { cn } from '@/lib/utils'

const TONE = { ivory: '', sand: 'on-sand', espresso: 'on-dark' }

export function Section({ id, tone, glyph, mood, className, children }: {
  id: string
  tone: keyof typeof TONE
  glyph: Glyph
  mood: Mood
  className?: string
  children: ReactNode
}) {
  return (
    <section id={id} data-section data-glyph={glyph} data-mood={mood} aria-labelledby={`${id}-title`} className={cn('stack-section', TONE[tone])}>
      <div data-drift className={cn('mx-auto flex min-h-lvh w-full max-w-[90rem] flex-col justify-center px-5 pt-26 pb-16 sm:px-10 lg:px-16 lg:pt-24 lg:pb-10', className)}>
        {children}
      </div>
    </section>
  )
}

/** The flat circle, and the space the mascot measures and stands in. */
export function Slot({ hero, className }: { hero?: boolean; className?: string }) {
  return (
    <div data-mascot-slot aria-hidden="true" className={cn('relative aspect-square shrink-0', hero ? 'slot-hero' : 'slot', className)}>
      <div className="absolute inset-[7%] rounded-full bg-disc" />
    </div>
  )
}

/** Heading, line and mascot on one side; the working part on the other. */
export function Split({ id, title, text, flip, children }: { id: string; title: string; text: string; flip?: boolean; children: ReactNode }) {
  return (
    <div className="grid items-center gap-8 lg:grid-cols-2 lg:gap-x-20">
      <div className={cn('flex min-w-0 flex-col gap-4', flip && 'lg:order-2')}>
        <h2 id={`${id}-title`} tabIndex={-1} className="max-w-[14ch]">{title}</h2>
        <p className="max-w-[44ch] text-lg text-muted-foreground">{text}</p>
        <Slot className="mx-auto mt-2" />
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  )
}
