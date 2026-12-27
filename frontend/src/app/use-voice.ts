import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, call, explain } from './api'
import { muted } from './memory'
import type { Chat } from './use-chat'
import { canRecord, record, samplesOf, whyNot, type Recording } from './voice/recorder'
import { Speaker } from './voice/speaker'
import { hasSound, LONGEST_SECONDS, toWav } from './voice/wav'

/** Time to read what was heard, and to stop it. */
export const CHECK_MS = 2000
const NOTHING = 'I didn’t hear anything. Try again a little closer, or type instead.'
const NO_RECORDING = 'This browser cannot record here. Voice needs a recent browser and a secure (https) page. You can type instead.'

export type Step =
  | { at: 'idle' }
  | { at: 'asking' } // for the microphone
  | { at: 'listening' }
  | { at: 'reading' }
  | { at: 'heard'; text: string }
const IDLE: Step = { at: 'idle' }

/** Speaking and listening. What was heard is sent like typed text, so every check stays the same. */
export function useVoice(chat: Chat, focusBox: () => void) {
  const { busy, draft, send, setDraft, reply } = chat
  const [step, setStep] = useState<Step>(IDLE)
  const [problem, setProblem] = useState('')
  const [speaking, setSpeaking] = useState(false)
  // Genie is quiet until the user has spoken once.
  const [used, setUsed] = useState(false)
  const [isMuted, setMuted] = useState(muted.get)
  const [speaker] = useState(() => new Speaker(setSpeaking))
  const recording = useRef<Recording | null>(null)
  // Everything that belongs to one tap on the microphone. Cancel ends it, whatever it waits for.
  const attempt = useRef<AbortController | null>(null)
  const loud = used && !isMuted

  const hush = useCallback(() => speaker.hush(), [speaker])
  const cancel = useCallback(() => {
    attempt.current?.abort()
    attempt.current = null
    recording.current?.cancel()
    recording.current = null
    setStep(IDLE)
  }, [])

  const nothingHeard = useCallback(() => {
    setStep(IDLE)
    setProblem(NOTHING)
    if (loud) void speaker.sayLine('nothing_heard')
  }, [loud, speaker])

  const start = async () => {
    hush()
    setProblem('')
    if (!canRecord()) return setProblem(NO_RECORDING)
    speaker.unlock()
    const mine = (attempt.current = new AbortController())
    setStep({ at: 'asking' })
    try {
      const started = await record()
      if (mine.signal.aborted) return started.cancel()
      recording.current = started
      setStep({ at: 'listening' })
    } catch (error) {
      if (mine.signal.aborted) return
      setStep(IDLE)
      setProblem(whyNot(error))
    }
  }

  const finish = useCallback(async () => {
    const mine = attempt.current
    const done = recording.current
    if (!mine || !done) return
    recording.current = null
    setStep({ at: 'reading' })
    let samples: Float32Array
    try {
      samples = await samplesOf(await done.stop())
    } catch {
      samples = new Float32Array() // a tap so short that nothing was recorded
    }
    if (mine.signal.aborted) return
    if (!hasSound(samples)) return nothingHeard()
    try {
      const { text } = await call<{ text: string }>('/api/voice/transcribe', {
        method: 'POST', body: new Blob([toWav(samples)], { type: 'audio/wav' }), signal: mine.signal,
      })
      if (mine.signal.aborted) return
      setUsed(true)
      setStep({ at: 'heard', text })
    } catch (error) {
      if (mine.signal.aborted) return
      if (error instanceof ApiError && error.code === 'NOTHING_HEARD') return nothingHeard()
      setStep(IDLE)
      setProblem(explain(error))
    }
  }, [nothingHeard])

  const listening = step.at === 'listening'
  useEffect(() => {
    if (!listening) return
    const timer = setTimeout(() => void finish(), LONGEST_SECONDS * 1000)
    return () => clearTimeout(timer)
  }, [listening, finish])

  const heard = step.at === 'heard' ? step.text : null
  const edit = useCallback(() => {
    if (heard === null) return
    setDraft([draft, heard].filter(Boolean).join('\n'))
    setStep(IDLE)
    focusBox()
  }, [draft, focusBox, heard, setDraft])
  const sendHeard = useCallback(() => {
    if (heard === null) return
    if (busy) return edit() // something else was sent meanwhile, so do not lose this
    setStep(IDLE)
    // Without `confirm`: that is for the button on the bill. These words must be a clear yes.
    void send(heard, { spoken: true })
  }, [busy, edit, heard, send])

  const latest = useRef(sendHeard)
  useEffect(() => { latest.current = sendHeard }, [sendHeard])
  useEffect(() => {
    if (heard === null) return
    const timer = setTimeout(() => latest.current(), CHECK_MS)
    return () => clearTimeout(timer)
  }, [heard])

  // Read each new answer aloud, once.
  const said = useRef(reply)
  useEffect(() => {
    if (!reply || said.current === reply) return
    said.current = reply
    if (loud && step.at === 'idle') void speaker.sayMessage(reply.id)
  }, [loud, reply, speaker, step.at])

  useEffect(() => () => {
    attempt.current?.abort()
    recording.current?.cancel()
    speaker.hush()
  }, [speaker])

  const toggleMute = () => {
    if (!isMuted) hush()
    muted.set(!isMuted)
    setMuted(!isMuted)
  }

  return {
    step, problem, speaking, used, isMuted, start, finish, cancel, edit, sendHeard, toggleMute, hush,
    clearProblem: () => setProblem(''),
  }
}
export type Voice = ReturnType<typeof useVoice>
