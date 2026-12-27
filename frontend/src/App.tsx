import { MotionConfig } from 'motion/react'
import { Nav } from '@/components/nav'
import { About } from '@/components/sections/about'
import { Ask } from '@/components/sections/ask'
import { Closing } from '@/components/sections/closing'
import { Confirm } from '@/components/sections/confirm'
import { Connect } from '@/components/sections/connect'
import { Features } from '@/components/sections/features'
import { Opening } from '@/components/sections/opening'
import { Safety } from '@/components/sections/safety'
import { Track } from '@/components/sections/track'
import { CartProvider } from '@/lib/cart'
import { leaveRequest } from '@/lib/handoff'
import { MascotLayer } from '@/mascot/mascot-layer'

export default function App() {
  return (
    <MotionConfig reducedMotion="user">
      <CartProvider>
        <Nav />
        <main className="relative isolate">
          <Opening onAsk={(text) => { leaveRequest(text); location.assign('/chat') }} />
          <About />
          <Ask />
          <Safety />
          <Confirm />
          <Track />
          <Features />
          <Connect />
          <Closing />
          <MascotLayer />
        </main>
      </CartProvider>
    </MotionConfig>
  )
}
