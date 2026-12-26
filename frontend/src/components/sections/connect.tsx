import { useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Section, Split } from '@/components/section'

const GROUPS = [
  ['Find', 'search_restaurants', 'get_menu'],
  ['Fill', 'add_to_cart', 'view_cart'],
  ['Confirm', 'preview_order', 'place_order'],
  ['Follow', 'track_order', 'cancel_order'],
]
const SNIPPET = `{
  "mcpServers": {
    "twiggy-genie": {
      "type": "http",
      "url": "https://YOUR_HOST/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_TOKEN"
      }
    }
  }
}`

export function Connect() {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(SNIPPET)
      setState('copied')
    } catch {
      setState('failed')
    }
    setTimeout(() => setState('idle'), 2200)
  }
  return (
    <Section id="connect" tone="ivory" glyph="plug" mood="open">
      <Split id="connect" flip title="Plug him into the assistant you already use" text="Eight tools over MCP, in four steps.">
        <dl className="grid grid-cols-1 gap-x-8 min-[420px]:grid-cols-2">
          {GROUPS.map(([name, ...tools]) => (
            <div key={name} className="border-t border-border py-4">
              <dt className="text-2xl font-medium tracking-tight">{name}</dt>
              {tools.map((t) => <dd key={t} className="mt-1 font-mono text-[0.9375rem] text-muted-foreground">{t}</dd>)}
            </div>
          ))}
        </dl>
        <div className="on-dark mt-4 rounded-3xl bg-background p-4 text-foreground sm:p-6">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-lg">MCP setup</h3>
            <Button size="sm" className="h-11" onClick={copy}>
              {state === 'copied' ? <Check /> : <Copy />}
              <span aria-live="polite">{state === 'copied' ? 'Copied' : state === 'failed' ? 'Select and copy' : 'Copy'}</span>
            </Button>
          </div>
          <pre tabIndex={0} aria-label="MCP configuration" className="mt-3 overflow-x-auto font-mono text-sm leading-relaxed"><code>{SNIPPET}</code></pre>
          <p className="mt-3 text-[0.9375rem] text-muted-foreground">Replace YOUR_HOST and YOUR_TOKEN with your own.</p>
        </div>
      </Split>
    </Section>
  )
}
