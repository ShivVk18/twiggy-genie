import { request } from '../api'

/** The best of the browser's own voices: the same language in India, then any other Indian one. */
export function pickVoice<V extends { lang: string }>(voices: V[], language: string): V | undefined {
  const other = language === 'hi-IN' ? 'en-IN' : 'hi-IN'
  const speaks = (want: string) => voices.find((v) => v.lang.replace('_', '-').toLowerCase() === want.toLowerCase())
  return speaks(language) ?? speaks(other)
}

/** Says one thing at a time. If it cannot, it stays quiet: everything is on the screen anyway. */
export class Speaker {
  private sound: AudioContext | null = null
  private playing: AudioBufferSourceNode | null = null
  private loading: AbortController | null = null
  private unlocked = false
  private onChange: (speaking: boolean) => void

  constructor(onChange: (speaking: boolean) => void) {
    this.onChange = onChange
  }

  /** Phones allow sound only after a tap, so call this inside one. */
  unlock() {
    try {
      this.sound ??= new AudioContext()
      void this.sound.resume().catch(() => {})
      if (!this.unlocked && 'speechSynthesis' in window) speechSynthesis.speak(new SpeechSynthesisUtterance(''))
      this.unlocked = true
    } catch { /* no sound on this device */ }
  }

  /** Only the id is sent: the server decides what is said. */
  sayMessage(id: number) {
    return this.say((signal) => request('/api/voice/speak', { method: 'POST', body: { message_id: id }, signal }))
  }

  sayLine(name: 'nothing_heard') {
    return this.say((signal) => request(`/api/voice/lines/${name}`, { signal }))
  }

  hush() {
    this.loading?.abort()
    this.loading = null
    if (this.playing) {
      this.playing.onended = null
      try { this.playing.stop() } catch { /* it had ended */ }
      this.playing = null
    }
    if ('speechSynthesis' in window) speechSynthesis.cancel()
    this.onChange(false)
  }

  private async say(ask: (signal: AbortSignal) => Promise<Response>) {
    this.hush()
    const control = (this.loading = new AbortController())
    try {
      const response = await ask(control.signal)
      if (response.status === 204) return
      if (response.headers.get('Content-Type')?.startsWith('audio/')) {
        const bytes = await response.arrayBuffer()
        await this.sound!.resume()
        const audio = await this.sound!.decodeAudioData(bytes)
        if (!control.signal.aborted) this.play(audio)
      } else {
        const { text, language } = await response.json()
        if (!control.signal.aborted) this.useBrowser(text, language)
      }
    } catch { /* quiet */ }
  }

  private play(audio: AudioBuffer) {
    const source = this.sound!.createBufferSource()
    source.buffer = audio
    source.connect(this.sound!.destination)
    source.onended = () => { this.playing = null; this.onChange(false) }
    source.start()
    this.playing = source
    this.onChange(true)
  }

  private useBrowser(text: string, language: string) {
    if (!('speechSynthesis' in window)) return
    const words = new SpeechSynthesisUtterance(text)
    const mine = this.loading
    const ended = () => { if (this.loading === mine) this.onChange(false) }
    words.lang = language
    words.voice = pickVoice(speechSynthesis.getVoices(), language) ?? null
    words.onend = words.onerror = ended
    speechSynthesis.speak(words)
    this.onChange(true)
  }
}
