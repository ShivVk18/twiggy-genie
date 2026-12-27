import { useEffect, useState } from 'react'
import { Mic, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CHECK_MS, type Voice } from '../use-voice'
import { LONGEST_SECONDS } from '../voice/wav'

const time = (seconds: number) => `0:${String(seconds).padStart(2, '0')}`

function Clock() {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const started = Date.now()
    const timer = setInterval(() => setSeconds(Math.min(LONGEST_SECONDS, Math.floor((Date.now() - started) / 1000))), 250)
    return () => clearInterval(timer)
  }, [])
  return <span aria-hidden="true" className="text-muted-foreground tabular-nums">{time(seconds)} / {time(LONGEST_SECONDS)}</span>
}

/** What the microphone is doing, above the text box. The box itself always stays usable. */
export function VoiceBar({ voice }: { voice: Voice }) {
  const { step, problem } = voice
  return (
    <>
      {problem && <p role="alert" className="mb-2 rounded-xl bg-secondary px-4 py-2.5">{problem}</p>}
      <div role="status" data-voice={step.at}>
        {step.at === 'asking' && (
          <div className="appear mb-2 flex items-center justify-between gap-3 rounded-xl bg-secondary py-2 pr-2 pl-4">
            <p>Allow the microphone to start…</p>
            <Button size="sm" variant="ghost" className="h-11" onClick={voice.cancel}>Cancel</Button>
          </div>
        )}
        {step.at === 'listening' && (
          <div className="appear mb-2 flex items-center gap-3 rounded-xl border border-primary bg-secondary py-2 pr-2 pl-4">
            <span aria-hidden="true" className="size-3 shrink-0 animate-pulse rounded-full bg-red-600" />
            <p className="mr-auto flex flex-wrap gap-x-2 font-medium">Listening… <Clock /></p>
            <Button size="sm" variant="ghost" className="h-11" onClick={voice.cancel}>Cancel</Button>
          </div>
        )}
        {step.at === 'reading' && (
          <div className="appear mb-2 flex items-center justify-between gap-3 rounded-xl bg-secondary py-2 pr-2 pl-4">
            <p>Writing down what you said…</p>
            <Button size="sm" variant="ghost" className="h-11" onClick={voice.cancel}>Cancel</Button>
          </div>
        )}
        {step.at === 'heard' && (
          <div className="appear mb-2 overflow-clip rounded-xl bg-secondary">
            <div className="grid gap-2 p-4 pb-3">
              <p className="text-sm text-muted-foreground">I heard this. Sending it in 2 seconds.</p>
              <p data-heard className="max-h-32 overflow-y-auto text-lg break-words">{step.text}</p>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" className="h-11" onClick={voice.cancel}>Cancel</Button>
                <Button size="sm" variant="outline" className="h-11" onClick={voice.edit}>Edit</Button>
                <Button size="sm" className="h-11" onClick={voice.sendHeard}>Send now</Button>
              </div>
            </div>
            <div aria-hidden="true" className="countdown h-1 bg-primary" style={{ animationDuration: `${CHECK_MS}ms` }} />
          </div>
        )}
      </div>
    </>
  )
}

export function MicButton({ voice, busy }: { voice: Voice; busy: boolean }) {
  const listening = voice.step.at === 'listening'
  return (
    <Button
      type="button"
      variant={listening ? 'default' : 'outline'}
      className="w-12 px-0"
      aria-label={listening ? 'Finish speaking' : 'Speak to Genie'}
      disabled={!listening && (busy || voice.step.at !== 'idle')}
      onClick={() => void (listening ? voice.finish() : voice.start())}
    >
      {listening ? <Square className="fill-current" /> : <Mic className="size-5" />}
    </Button>
  )
}
