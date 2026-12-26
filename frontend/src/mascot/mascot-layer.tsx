import { useEffect, useRef } from 'react'
import { useReducedMotion } from 'motion/react'
import { Engine, setEngine } from './engine'

/** One fixed layer for the one mascot. The PNG shows only when WebGL cannot run. */
export function MascotLayer() {
  const layer = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const img = useRef<HTMLImageElement>(null)
  const reduced = !!useReducedMotion()

  useEffect(() => {
    const e = new Engine(layer.current!, canvas.current!, img.current!, reduced)
    setEngine(e)
    return () => {
      setEngine(null)
      e.destroy()
    }
  }, [reduced])

  return (
    <div ref={layer} data-mode="loading" className="group pointer-events-none fixed inset-x-0 top-0 h-lvh overflow-clip">
      <canvas ref={canvas} aria-hidden="true" className="absolute inset-0 h-full w-full group-data-[mode=png]:invisible" />
      <img
        ref={img}
        src="/mascot.png"
        width={960}
        height={960}
        alt="Twiggy Genie, a small floating robot chef carrying a serving dome"
        className="absolute top-0 left-0 h-auto max-w-none opacity-0 group-data-[mode=png]:opacity-100"
      />
    </div>
  )
}
