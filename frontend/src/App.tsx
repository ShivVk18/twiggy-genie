import { useState } from 'react'
import { MotionConfig } from 'motion/react'
import { Nav } from '@/components/nav'
import { Ask } from '@/components/sections/ask'
import { Closing } from '@/components/sections/closing'
import { Confirm } from '@/components/sections/confirm'
import { Connect } from '@/components/sections/connect'
import { Opening } from '@/components/sections/opening'
import { Safety } from '@/components/sections/safety'
import { Track } from '@/components/sections/track'
import { CartProvider } from '@/lib/cart'
import { goTo } from '@/mascot/engine'
import { MascotLayer } from '@/mascot/mascot-layer'

export default function App() {
  const [request, setRequest] = useState<{ text: string; n: number } | null>(null)
  return (
    <MotionConfig reducedMotion="user">
      <CartProvider>
        <Nav />
        <main className="relative isolate">
          <Opening onAsk={(text) => { setRequest((r) => ({ text, n: (r?.n ?? 0) + 1 })); goTo('ask') }} />
          <Ask request={request} />
          <Safety />
          <Confirm />
          <Track />
          <Connect />
          <Closing />
          <MascotLayer />
        </main>
      </CartProvider>
    </MotionConfig>
  )
}
