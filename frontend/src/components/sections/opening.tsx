import { useState } from 'react'
import { motion } from 'motion/react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Section, Slot } from '@/components/section'

const EXAMPLE = 'Spicy veg dinner under ₹300, no peanuts'

export function Opening({ onAsk }: { onAsk(text: string): void }) {
  const [text, setText] = useState('')
  return (
    <Section id="top" tone="espresso" glyph="cutlery" mood="happy" className="pb-10">
      <div className="grid items-center gap-6 lg:grid-cols-2 lg:gap-x-16">
        <motion.div initial={{ y: 14 }} animate={{ y: 0 }} transition={{ duration: 0.6, ease: [0.2, 0.7, 0.2, 1] }} className="order-2 flex min-w-0 flex-col gap-5 lg:order-1 lg:gap-7">
          <h1 id="top-title" tabIndex={-1}>Order dinner in one sentence</h1>
          <p className="max-w-[40ch] text-lg text-muted-foreground lg:text-xl">
            Twiggy Genie orders food for you in our own chat, or inside Claude, Codex, Cursor and other assistants.
          </p>
          <form
            className="flex w-full max-w-xl flex-col gap-3 sm:flex-row"
            onSubmit={(e) => {
              e.preventDefault()
              onAsk(text.trim())
            }}
          >
            <Input name="request" autoComplete="off" maxLength={200} aria-label="What would you like to eat?" value={text} onChange={(e) => setText(e.target.value)} placeholder={EXAMPLE} />
            <Button type="submit">Ask Genie</Button>
          </form>
        </motion.div>
        <Slot hero className="order-1 mx-auto lg:order-2 lg:left-[7%] lg:mr-0" />
      </div>
    </Section>
  )
}
