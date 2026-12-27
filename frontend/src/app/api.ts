import axios, { type AxiosResponse } from 'axios'

export type Trouble = 'offline' | 'expired' | 'refused' | 'busy' | 'limit' | 'server'

export class ApiError extends Error {
  kind: Trouble
  code: string | null
  status: number
  constructor(kind: Trouble, message: string, code: string | null = null, status = 0) {
    super(message)
    this.kind = kind
    this.code = code
    this.status = status
  }
}

export const OFFLINE = 'No connection to Genie. Check your internet and try again.'
export const EXPIRED = 'Your session ended. Log in or start again. What you typed is kept.'

/** The page listens to this, because any request can be the one that finds the session gone. */
export const expired = new EventTarget()

interface Options {
  method?: string
  body?: unknown
  signal?: AbortSignal
}

/** The fetch adapter, because only that one can hand over an answer while it is still arriving. */
const http = axios.create({ adapter: 'fetch', validateStatus: () => true })

/** The cookie goes along by itself. No token is ever in our hands here. */
async function send<T>(path: string, { method = 'GET', body, signal }: Options, responseType: 'json' | 'stream') {
  try {
    // A Blob brings its own type, which axios would replace with that of a form.
    const headers = body instanceof Blob ? { 'Content-Type': body.type } : undefined
    return await http.request<T>({ url: path, method, data: body, signal, headers, responseType })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError('offline', OFFLINE)
  }
}
const isOk = ({ status }: AxiosResponse) => status >= 200 && status < 300

/** For event streams and sound: the body can be read while it arrives. */
export async function request(path: string, options: Options = {}): Promise<Response> {
  const answer = await send<ReadableStream<Uint8Array> | null>(path, options, 'stream')
  const response = new Response(answer.status === 204 ? null : answer.data, {
    status: answer.status,
    headers: Object.entries(answer.headers).map(([name, value]) => [name, String(value)]),
  })
  if (response.ok) return response
  throw problem(path, response.status, await response.json().catch(() => null))
}

/** Answers that were asked for before the page that needs them was drawn. */
const early = new Map<string, Promise<AxiosResponse>>()

/** Ask now, together, for what a page will need. Each answer is used once, so none gets old. */
export function askEarly(paths: string[]) {
  for (const path of paths) {
    const answer = send(path, {}, 'json')
    answer.catch(() => {}) // whoever uses it hears of it
    early.set(path, answer)
  }
}
/** After a login they would be the answers for somebody else. */
export const forgetEarly = () => early.clear()

export async function call<T>(path: string, options: Options = {}): Promise<T> {
  const ready = options.method || options.signal ? undefined : early.get(path)
  if (ready) early.delete(path)
  const answer = await (ready ?? send<T>(path, options, 'json'))
  if (isOk(answer)) return answer.status === 204 ? (undefined as T) : answer.data
  throw problem(path, answer.status, answer.data)
}

function problem(path: string, status: number, body: unknown) {
  const answer = (body && typeof body === 'object' ? body : {}) as { message?: unknown; code?: string }
  // Always a whole sentence, unless something between us and the server answered instead of it.
  const message = typeof answer.message === 'string' ? answer.message : 'That did not work. Please try again.'
  if (status === 401 && !path.startsWith('/api/web/')) {
    expired.dispatchEvent(new Event('expired'))
    return new ApiError('expired', EXPIRED)
  }
  if (status === 503 && answer.code) return new ApiError('server', message, answer.code)
  if (status === 503) return new ApiError('server', 'Genie is not available right now. Please try again later.')
  if (status >= 500) return new ApiError('server', 'Something went wrong on our side. Please try again.')
  if (status === 429) return new ApiError('limit', message)
  if (answer.code === 'CHAT_BUSY') return new ApiError('busy', `${message} Wait for it, then send again.`)
  return new ApiError('refused', message, answer.code ?? null, status)
}

export const explain = (error: unknown) => (error instanceof ApiError ? error.message : 'Something went wrong. Please try again.')
