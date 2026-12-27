import type { ErrorEnvelope, RecordItem } from './types'

export type QueryValue = string | number | boolean | null | undefined

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly details: Record<string, unknown>
  readonly current: RecordItem | null | undefined
  readonly retryAfter: number | null

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    current: RecordItem | null | undefined = undefined,
    retryAfter: number | null = null,
  ) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
    this.current = current
    this.retryAfter = retryAfter
  }

  get isConflict(): boolean {
    return this.status === 409 && this.code === 'rev_mismatch'
  }
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE'
  body?: unknown
  rawBody?: BodyInit
  contentType?: string
  query?: Record<string, QueryValue>
  signal?: AbortSignal
}

type CsrfProvider = () => string | null
type UnauthorizedHandler = () => void

let csrfProvider: CsrfProvider = () => null
let unauthorizedHandler: UnauthorizedHandler | null = null

export function setCsrfProvider(provider: CsrfProvider): void {
  csrfProvider = provider
}

export function setUnauthorizedHandler(handler: UnauthorizedHandler | null): void {
  unauthorizedHandler = handler
}

function buildUrl(path: string, query?: Record<string, QueryValue>): string {
  if (!query) return path
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === '') continue
    params.set(key, String(value))
  }
  const qs = params.toString()
  return qs ? `${path}?${qs}` : path
}

function shouldNotifyUnauthorized(path: string): boolean {
  return path !== '/api/admin/login' && path !== '/api/admin/session'
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = (options.method ?? 'GET').toUpperCase()
  const headers: Record<string, string> = { Accept: 'application/json' }
  let body: BodyInit | undefined
  if (options.rawBody !== undefined) {
    body = options.rawBody
    if (options.contentType) headers['Content-Type'] = options.contentType
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.body)
  }
  if (method !== 'GET' && method !== 'HEAD') {
    const csrf = csrfProvider()
    if (csrf) headers['X-CSRF-Token'] = csrf
  }

  let response: Response
  try {
    response = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body,
      credentials: 'same-origin',
      signal: options.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError(0, 'network_error', '无法连接本地服务，请确认服务正在运行')
  }

  let payload: unknown = null
  const text = await response.text()
  if (text) {
    try {
      payload = JSON.parse(text)
    } catch {
      payload = null
    }
  }

  if (!response.ok) {
    const envelope = payload as Partial<ErrorEnvelope> | null
    const retryAfterHeader = response.headers.get('retry-after')
    const retryAfter = retryAfterHeader ? Number(retryAfterHeader) : null
    const apiError = new ApiError(
      response.status,
      envelope?.error?.code ?? 'http_error',
      envelope?.error?.message ?? `请求失败（HTTP ${response.status}）`,
      envelope?.error?.details ?? {},
      envelope?.current,
      Number.isFinite(retryAfter) ? retryAfter : null,
    )
    if (response.status === 401 && shouldNotifyUnauthorized(path) && unauthorizedHandler) {
      unauthorizedHandler()
    }
    throw apiError
  }

  return payload as T
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return '发生未知错误'
}
