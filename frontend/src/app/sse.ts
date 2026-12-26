export interface ServerEvent {
  event: string
  // Each event has its own shape; see types.ts.
  data: unknown
}

/**
 * Reads Server-Sent Events from the body of a fetch.
 *
 * EventSource cannot send a POST, so this does its work. The network cuts the stream anywhere: in
 * the middle of an event, of a line, or of one letter such as ₹, which is three bytes. So keep what
 * is unfinished until the rest arrives.
 */
export async function* readEvents(body: ReadableStream<Uint8Array>, onBytes?: () => void): AsyncGenerator<ServerEvent> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let waiting = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return // an event without its empty line at the end was cut off: drop it
      onBytes?.()
      waiting += decoder.decode(value, { stream: true })
      const blocks = waiting.split(/\r?\n\r?\n/)
      waiting = blocks.pop()!
      for (const block of blocks) {
        let event = 'message'
        const data: string[] = []
        for (const line of block.split(/\r?\n/)) {
          if (line.startsWith('event:')) event = line.slice(6).trim()
          else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''))
        }
        if (data.length) yield { event, data: JSON.parse(data.join('\n')) }
      }
    }
  } finally {
    reader.cancel().catch(() => {})
  }
}
