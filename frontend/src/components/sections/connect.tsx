import { ConnectGuide } from '@/components/connect-guide'
import { Button } from '@/components/ui/button'
import { Section, Split } from '@/components/section'

export function Connect() {
  return (
    <Section id="connect" tone="ivory" glyph="plug" mood="open">
      <Split id="connect" flip title="Plug him into the assistant you already use" text="Twiggy Genie is also an MCP server. Choose your assistant, copy the setup, and order food from there. Your diet and allergies are still checked by us.">
        <ConnectGuide token="YOUR_TOKEN" />
        <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-3">
          <Button asChild><a href="/connect">Get my token</a></Button>
          <p className="max-w-[36ch] text-muted-foreground">It is filled in for you there. Try it as a guest, without an account.</p>
        </div>
      </Split>
    </Section>
  )
}
