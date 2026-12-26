import { useEffect, useRef, useState } from 'react'
import { motion } from 'motion/react'
import { makeRoute } from '@/mascot/route'
import { useMascot } from '@/mascot/store'
import { cn } from '@/lib/utils'

const STOPS = ['Placed', 'Accepted', 'Preparing', 'Out for delivery', 'Delivered']

export function Track() {
  const { stop, section } = useMascot()
  const stage = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ w: 1280, h: 800 })
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setSize({ w: e.contentRect.width, h: e.contentRect.height }))
    ro.observe(stage.current!)
    return () => ro.disconnect()
  }, [])
  const route = makeRoute(size.w, size.h)
  const lit = section < 4 ? -1 : stop

  return (
    <section id="track" data-section data-glyph="chat" data-mood="open" aria-labelledby="track-title" className="stack-section on-dark">
      <div className="sticky top-0 h-lvh">
        <div data-drift className="h-full">
          <div ref={stage} data-stage className="relative h-svh">
            <div className="mx-auto max-w-[90rem] px-5 pt-24 sm:px-10 lg:px-16 lg:pt-28">
              <h2 id="track-title" tabIndex={-1}>Follow it to your door</h2>
              <p className="mt-3 text-lg text-muted-foreground">A sample order, from yes to doorstep.</p>
            </div>
            <svg className="absolute inset-0 h-full w-full" aria-hidden="true">
              <path d={route.d} pathLength={1} fill="none" className="stroke-disc" strokeWidth={4} strokeLinecap="round" />
              <path data-route-line d={route.d} pathLength={1} fill="none" className="stroke-primary" strokeWidth={4} strokeDasharray="1 1" style={{ strokeDashoffset: 1 }} />
            </svg>
            <ol>
              {STOPS.map((s, i) => {
                const on = i <= lit
                const p = route.stops[i]
                return (
                  <li key={s} aria-current={i === lit ? 'step' : undefined} className="absolute top-0 left-0" style={{ transform: `translate(${p.x}px, ${p.y}px)` }}>
                    <motion.span
                      aria-hidden="true"
                      initial={false}
                      animate={{ scale: i === lit ? 1 : 0.4, opacity: i === lit ? 1 : 0 }}
                      transition={{ type: 'spring', stiffness: 260, damping: 22 }}
                      className="absolute -top-5 -left-5 size-10 rounded-full border-2 border-ring"
                    />
                    <span aria-hidden="true" className={cn('absolute -top-2.5 -left-2.5 size-5 rounded-full border-2 border-primary transition-colors', on ? 'bg-ring' : 'bg-background')} />
                    <span className={cn('absolute top-6 left-0 -translate-x-1/2 bg-background px-1 whitespace-nowrap transition-colors lg:text-lg', on ? 'text-foreground' : 'text-muted-foreground')}>{s}</span>
                  </li>
                )
              })}
            </ol>
          </div>
        </div>
      </div>
    </section>
  )
}
