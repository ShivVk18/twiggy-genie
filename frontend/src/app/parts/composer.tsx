import { useLayoutEffect, type ReactNode, type RefObject } from 'react'
import { ArrowUp, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'

const MOST = 1000 // the same as the server's

interface Props {
  box: RefObject<HTMLTextAreaElement | null>
  value: string
  busy: boolean
  placeholder: string
  /** The microphone button. */
  children?: ReactNode
  onChange(text: string): void
  onSend(): void
  onStop(): void
}

export function Composer({ box, value, busy, placeholder, children, onChange, onSend, onStop }: Props) {
  useLayoutEffect(() => {
    const el = box.current!
    el.style.height = 'auto'
    el.style.height = `${Math.min(el.scrollHeight + 2, 160)}px`
  }, [box, value])

  return (
    <form
      className="flex items-end gap-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (!busy) onSend()
        box.current?.focus()
      }}
    >
      <textarea
        ref={box}
        name="message"
        rows={1}
        maxLength={MOST}
        autoComplete="off"
        enterKeyHint="send"
        aria-label="Message to Genie"
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
          e.preventDefault()
          e.currentTarget.form!.requestSubmit()
        }}
        className="min-h-12 min-w-0 flex-1 resize-none rounded-xl border border-input bg-background px-4 py-2.75 text-base placeholder:truncate placeholder:text-muted-foreground"
      />
      {children}
      {busy ? (
        <Button key="stop" type="button" className="px-4 sm:px-5" onClick={() => { onStop(); box.current?.focus() }}><Square className="fill-current" /><span className="sr-only sm:not-sr-only">Stop</span></Button>
      ) : (
        <Button key="send" type="submit" disabled={!value.trim()} className="px-4 sm:px-5"><ArrowUp /><span className="sr-only sm:not-sr-only">Send</span></Button>
      )}
    </form>
  )
}
