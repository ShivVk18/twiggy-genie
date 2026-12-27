import assert from 'node:assert/strict'
import { test } from 'node:test'
import { hasSound, RATE, toWav } from '../src/app/voice/wav.ts'

const tone = (seconds: number, level: number) =>
  Float32Array.from({ length: seconds * RATE }, (_, i) => level * Math.sin(i / 10))

test('silence, a quiet room and a click are not speech', () => {
  assert.equal(hasSound(new Float32Array()), false)
  assert.equal(hasSound(new Float32Array(3 * RATE)), false)
  assert.equal(hasSound(tone(3, 0.004)), false)
  const click = new Float32Array(3 * RATE)
  click.set(tone(0.05, 0.9), RATE)
  assert.equal(hasSound(click), false)
})

test('one soft short word is speech', () => {
  const word = new Float32Array(2 * RATE)
  word.set(tone(0.25, 0.04), RATE)
  assert.equal(hasSound(word), true)
})

test('the WAV has the right header, and 30 seconds at most', () => {
  const wav = new DataView(toWav(new Float32Array([0, 1, -1, 2])))
  assert.equal(wav.byteLength, 44 + 8)
  assert.equal(wav.getUint32(24, true), RATE)
  assert.deepEqual([0, 1, 2, 3].map((i) => wav.getInt16(44 + i * 2, true)), [0, 32767, -32768, 32767])
  assert.equal(toWav(new Float32Array(31 * RATE)).byteLength, 44 + 30 * RATE * 2)
})
