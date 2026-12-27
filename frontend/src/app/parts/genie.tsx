import mascot from '@/assets/mascot.webp'
import { useEffect, useRef, useState } from 'react'
import { useReducedMotion } from 'motion/react'
import type { Mood } from '@/mascot/face'
import { Renderer, type Pose } from '@/mascot/renderer'
import { ART } from '@/mascot/rig'
import { cn } from '@/lib/utils'

/** The part of the artwork that is shown, so that his eyes can be read at this size. */
const VIEW = { x: 540, y: 335, span: 690 }

/**
 * A small portrait: the landing page's mascot and faces, drawn by the same renderer.
 *
 * Only his face moves. He stays in his own frame, so he can never cover any text.
 */
export function Genie({ mood, className }: { mood: Mood; className?: string }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const want = useRef(mood)
  const poke = useRef(() => {})
  const [plain, setPlain] = useState(false)
  const reduced = !!useReducedMotion()

  useEffect(() => {
    want.current = mood
    poke.current()
  }, [mood])

  useEffect(() => {
    const el = canvas.current!
    let stopped = false
    let raf = 0
    let timer = 0
    const img = new Image()
    img.src = mascot
    img.decode().then(() => {
      if (stopped) return
      const w = el.clientWidth
      const size = (ART / VIEW.span) * w
      const pose: Pose = {
        x: w / 2 - (VIEW.x / ART - 0.5) * size, y: w / 2 - (VIEW.y / ART - 0.5) * size, size,
        angle: 0, sx: 1, sy: 1, clip: 1e5, bend: [0, 0, 0, 0, 0], wave: 0, time: 0,
      }
      const r = new Renderer(el, img)
      r.resize(w, w)
      r.setGlyph('cutlery')
      let shown = want.current
      let lid = 1
      let shutting = false
      let last = 0
      let blinkAt = performance.now() + 2500

      const frame = (now: number) => {
        const dt = last ? Math.min(0.05, (now - last) / 1000) : 0.016
        last = now
        if (reduced) shown = want.current
        else {
          if (want.current !== shown || now >= blinkAt) shutting = true
          lid = shutting ? Math.max(0, lid - dt * 14) : Math.min(1, lid + dt * 10)
          if (shutting && lid === 0) {
            shutting = false
            shown = want.current // faces change behind a blink
            blinkAt = now + 2600 + Math.random() * 3200
          }
        }
        r.setFace({ mood: shown, lookX: 0, lookY: 0, lid, time: reduced ? 0 : now / 1000 })
        r.draw(pose, [])
        el.dataset.shown = shown
        const moving = !reduced && (shutting || lid < 1 || shown === 'scan' || shown === 'heart')
        if (moving) raf = requestAnimationFrame(frame)
        else {
          last = 0
          raf = 0
          if (!reduced) timer = window.setTimeout(wake, Math.max(0, blinkAt - now))
        }
      }
      const wake = () => {
        clearTimeout(timer)
        if (!raf && !stopped) raf = requestAnimationFrame(frame)
      }
      poke.current = wake
      wake()
    }).catch(() => setPlain(true)) // no WebGL: show the picture itself
    return () => {
      stopped = true
      poke.current = () => {}
      cancelAnimationFrame(raf)
      clearTimeout(timer)
    }
  }, [reduced])

  return (
    <div aria-hidden="true" data-genie={mood} className={cn('relative aspect-square shrink-0 overflow-clip rounded-2xl bg-disc', className)}>
      {plain ? (
        <img src={mascot} alt="" className="absolute max-w-none" style={{ width: `${(ART / VIEW.span) * 100}%`, left: `${(0.5 - VIEW.x / VIEW.span) * 100}%`, top: `${(0.5 - VIEW.y / VIEW.span) * 100}%` }} />
      ) : (
        <canvas ref={canvas} className="absolute inset-0 size-full" />
      )}
    </div>
  )
}
