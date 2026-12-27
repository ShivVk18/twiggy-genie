/** Plain functions on sound samples. The server checks the same things again, in recording.py. */

export const RATE = 16_000
export const LONGEST_SECONDS = 30

const FRAME = RATE / 50 // 20 ms
const LOUD = 0.01 // a quiet room is around 0.003, soft speech around 0.03
const LOUD_FRAMES = 8 // 160 ms, which is shorter than any spoken word

/** Speech models invent words for silence, so silence must never reach one. */
export function hasSound(samples: Float32Array): boolean {
  let loud = 0
  for (let start = 0; start + FRAME <= samples.length; start += FRAME) {
    let sum = 0
    for (let i = start; i < start + FRAME; i++) sum += samples[i] * samples[i]
    if (Math.sqrt(sum / FRAME) > LOUD && ++loud === LOUD_FRAMES) return true
  }
  return false
}

/** A WAV file: one channel, 16 bits, 30 seconds at most. */
export function toWav(samples: Float32Array): ArrayBuffer {
  const length = Math.min(samples.length, LONGEST_SECONDS * RATE)
  const file = new ArrayBuffer(44 + length * 2)
  const view = new DataView(file)
  const word = (at: number, text: string) => { for (let i = 0; i < 4; i++) view.setUint8(at + i, text.charCodeAt(i)) }
  word(0, 'RIFF')
  view.setUint32(4, 36 + length * 2, true)
  word(8, 'WAVE')
  word(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, RATE, true)
  view.setUint32(28, RATE * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  word(36, 'data')
  view.setUint32(40, length * 2, true)
  for (let i = 0; i < length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true)
  }
  return file
}
