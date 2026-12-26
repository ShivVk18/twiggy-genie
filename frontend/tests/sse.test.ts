import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readEvents } from '../src/app/sse.ts'

const TEXT = 'event: text\ndata: {"text":"₹300 में, नमस्ते"}\n\n: ping\n\nevent: done\r\ndata: {"a":\r\ndata: 1}\r\n\r\n'
const WANT = [{ event: 'text', data: { text: '₹300 में, नमस्ते' } }, { event: 'done', data: { a: 1 } }]

function stream(bytes: Uint8Array, cuts: number[]) {
  return new ReadableStream<Uint8Array>({
    start(out) {
      const at = [0, ...cuts, bytes.length]
      for (let i = 1; i < at.length; i++) out.enqueue(bytes.slice(at[i - 1], at[i]))
      out.close()
    },
  })
}
async function all(body: ReadableStream<Uint8Array>) {
  const events = []
  for await (const event of readEvents(body)) events.push(event)
  return events
}

test('events are the same wherever the network cuts them', async () => {
  const bytes = new TextEncoder().encode(TEXT)
  for (let a = 0; a <= bytes.length; a++) assert.deepEqual(await all(stream(bytes, [a])), WANT, `cut at ${a}`)
  const every = Array.from({ length: bytes.length - 1 }, (_, i) => i + 1)
  assert.deepEqual(await all(stream(bytes, every)), WANT)
})

test('an event that was cut off is dropped', async () => {
  assert.deepEqual(await all(stream(new TextEncoder().encode('data: 1\n\nevent: text\ndata: {"te'), [])), [{ event: 'message', data: 1 }])
})
