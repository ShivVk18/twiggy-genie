import { RATE } from './wav'

/** Chrome and Firefox record webm, Safari mp4. Whatever comes first in this list and works. */
const TYPES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus']

export interface Recording {
  /** The microphone is off again after either of these. */
  stop(): Promise<Blob>
  cancel(): void
}

/** The browser gives no microphone to a page that came over plain http, except on localhost. */
export const canRecord = () =>
  !!navigator.mediaDevices?.getUserMedia && 'MediaRecorder' in window && 'OfflineAudioContext' in window

export async function record(): Promise<Recording> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  })
  const off = () => stream.getTracks().forEach((track) => track.stop())
  try {
    const mimeType = TYPES.find((type) => MediaRecorder.isTypeSupported(type))
    const recorder = new MediaRecorder(stream, mimeType ? { mimeType } : undefined)
    const parts: Blob[] = []
    recorder.ondataavailable = (event) => parts.push(event.data)
    const ended = new Promise<Blob>((done) => {
      recorder.onstop = () => { off(); done(new Blob(parts, { type: recorder.mimeType })) }
    })
    recorder.start()
    const end = () => { if (recorder.state !== 'inactive') recorder.stop() }
    return { stop: () => { end(); return ended }, cancel: end }
  } catch (error) {
    off()
    throw error
  }
}

/** Undo the browser's own format. This also changes the sound to our rate. */
export async function samplesOf(recording: Blob): Promise<Float32Array> {
  const sound = await new OfflineAudioContext(1, 1, RATE).decodeAudioData(await recording.arrayBuffer())
  const mixed = sound.getChannelData(0).slice()
  for (let channel = 1; channel < sound.numberOfChannels; channel++) {
    const more = sound.getChannelData(channel)
    for (let i = 0; i < mixed.length; i++) mixed[i] += more[i]
  }
  return mixed.map((sample) => sample / sound.numberOfChannels)
}

export function whyNot(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError' || name === 'SecurityError') return 'Genie may not use your microphone. Allow it in your browser’s settings for this site, or type instead.'
  if (name === 'NotFoundError') return 'No microphone was found. You can type instead.'
  if (name === 'NotReadableError') return 'Another app is using your microphone. Close it and try again, or type instead.'
  return 'The recording did not work. Try again, or type instead.'
}
