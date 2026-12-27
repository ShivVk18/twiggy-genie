import { useState } from 'react'
import { Tabs } from 'radix-ui'
import { Check, Copy } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CLIENTS, mcpUrl } from '@/lib/connect'

const TAB = 'min-h-11 cursor-pointer rounded-full bg-secondary px-4 text-[0.9375rem] font-medium whitespace-nowrap transition-colors hover:bg-disc data-[state=active]:bg-primary data-[state=active]:text-primary-foreground'

/** One tab for each assistant, with text that is ready to copy. */
export function ConnectGuide({ token }: { token: string }) {
  const [state, setState] = useState('')
  const copy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      setState(id)
    } catch {
      setState('failed')
    }
    setTimeout(() => setState(''), 2200)
  }
  return (
    <Tabs.Root defaultValue={CLIENTS[0].id} className="min-w-0">
      <Tabs.List aria-label="Your assistant" className="flex flex-wrap gap-2">
        {CLIENTS.map((c) => <Tabs.Trigger key={c.id} value={c.id} className={TAB}>{c.name}</Tabs.Trigger>)}
      </Tabs.List>
      {CLIENTS.map((c) => {
        const text = c.snippet(mcpUrl(), token)
        return (
          <Tabs.Content key={c.id} value={c.id} className="on-dark mt-4 rounded-3xl bg-background p-4 text-foreground sm:p-6">
            <div className="flex items-start justify-between gap-3">
              <p className="min-w-0 pt-2 break-words">{c.where}</p>
              <Button size="sm" className="h-11" onClick={() => void copy(c.id, text)}>
                {state === c.id ? <Check /> : <Copy />}
                <span aria-live="polite">{state === c.id ? 'Copied' : state === 'failed' ? 'Select and copy' : 'Copy'}</span>
              </Button>
            </div>
            <pre tabIndex={0} aria-label={`Setup for ${c.name}`} className="mt-3 font-mono text-sm leading-relaxed wrap-anywhere whitespace-pre-wrap"><code>{text}</code></pre>
            {c.after && <p className="mt-3 text-[0.9375rem] text-muted-foreground">{c.after}</p>}
          </Tabs.Content>
        )
      })}
    </Tabs.Root>
  )
}
