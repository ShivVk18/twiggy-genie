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

/** The cookie goes along by itself. No token is ever in our hands here. */
export async function request(path: string, { method = 'GET', body, signal }: Options = {}): Promise<Response> {
  let response: Response
  try {
    response = await fetch(path, {
      method,
      signal,
      // A Blob brings its own type.
      headers: body === undefined || body instanceof Blob ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined || body instanceof Blob ? body : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError('offline', OFFLINE)
  }
  if (response.ok) return response
  throw await problem(path, response)
}

export async function call<T>(path: string, options?: Options): Promise<T> {
  const response = await request(path, options)
  return response.status === 204 ? (undefined as T) : response.json()
}

async function problem(path: string, response: Response) {
  const answer = await response.json().catch(() => ({}))
  const said: unknown = answer.message ?? answer.detail
  const first = Array.isArray(said) ? String(said[0]?.msg ?? '').replace(/^Value error, /, '') : null
  const message = typeof said === 'string' ? said : first || 'That did not work. Please try again.'
  if (response.status === 401 && !path.startsWith('/api/web/')) {
    expired.dispatchEvent(new Event('expired'))
    return new ApiError('expired', EXPIRED)
  }
  if (response.status === 503 && answer.code) return new ApiError('server', `${message}.`, answer.code)
  if (response.status === 503) return new ApiError('server', 'Genie is not available right now. Please try again later.')
  if (response.status >= 500) return new ApiError('server', 'Something went wrong on our side. Please try again.')
  if (response.status === 429) return new ApiError('limit', `${message}.`)
  if (response.status === 409 && !answer.code && path === '/api/chat') return new ApiError('busy', `${message}. Wait for it, then send again.`)
  return new ApiError('refused', /[.!?]$/.test(message) ? message : `${message}.`, answer.code ?? null, response.status)
}

export const explain = (error: unknown) => (error instanceof ApiError ? error.message : 'Something went wrong. Please try again.')
