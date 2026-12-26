import { Button } from '@/components/ui/button'
import { Section, Slot } from '@/components/section'
import { goTo } from '@/mascot/engine'

export function Closing() {
  return (
    <Section id="closing" tone="espresso" glyph="cutlery" mood="happy" className="pb-6 lg:pb-8">
      <div className="grid flex-1 items-center gap-8 lg:grid-cols-2 lg:gap-x-16">
        <Slot hero className="mx-auto lg:order-2 lg:left-[7%] lg:mr-0" />
        <div className="flex min-w-0 flex-col items-start gap-7">
          <h2 id="closing-title" tabIndex={-1} className="text-[clamp(2.6rem,1.2rem+5vw,6.5rem)] leading-[0.98]">What are you craving?</h2>
          <Button onClick={() => goTo('ask')}>Tell the Genie</Button>
        </div>
      </div>
      <footer className="mt-8 flex flex-col gap-2 border-t border-border pt-5 text-[0.9375rem] text-muted-foreground md:flex-row md:justify-between">
        <span className="text-foreground">Twiggy Genie</span>
        <span>All dishes, prices and orders on this page are samples.</span>
      </footer>
    </Section>
  )
}
