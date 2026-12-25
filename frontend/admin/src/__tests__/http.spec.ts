import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  ApiError,
  apiFetch,
  errorMessage,
  setCsrfProvider,
  setUnauthorizedHandler,
} from '@/api/http'

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

afterEach(() => {
  setCsrfProvider(() => null)
  setUnauthorizedHandler(null)
})

describe('apiFetch', () => {
  it('sends GET requests with JSON accept header and builds query strings', async () => {
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ items: [], total: 0 }))
    vi.stubGlobal('fetch', fetchMock)
    const result = await apiFetch('/api/admin/collections/c/records', {
      query: { offset: 0, limit: 50, q: '', deleted: 'exclude', before_rev: undefined, flag: false },
    })
    expect(result).toEqual({ items: [], total: 0 })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/admin/collections/c/records?offset=0&limit=50&deleted=exclude&flag=false')
    expect(init.method).toBe('GET')
    expect(init.credentials).toBe('same-origin')
    expect(init.headers.Accept).toBe('application/json')
    expect(init.headers['X-CSRF-Token']).toBeUndefined()
    expect(init.headers['Content-Type']).toBeUndefined()
    expect(init.body).toBeUndefined()
  })

  it('serializes JSON bodies and injects the CSRF header on unsafe methods only', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => jsonResponse({ ok: true }))
    vi.stubGlobal('fetch', fetchMock)
    setCsrfProvider(() => 'csrf-token-123')

    await apiFetch('/api/admin/collections', { method: 'POST', body: { name: 'todo.tasks', mode: 'doc' } })
    let [, init] = fetchMock.mock.calls[0]
    expect(init.headers['X-CSRF-Token']).toBe('csrf-token-123')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(JSON.parse(init.body)).toEqual({ name: 'todo.tasks', mode: 'doc' })

    await apiFetch('/api/admin/backups', { method: 'POST' })
    ;[, init] = fetchMock.mock.calls[1]
    expect(init.body).toBeUndefined()
    expect(init.headers['X-CSRF-Token']).toBe('csrf-token-123')

    await apiFetch('/api/admin/overview')
    ;[, init] = fetchMock.mock.calls[2]
    expect(init.headers['X-CSRF-Token']).toBeUndefined()
  })

  it('normalizes rev_mismatch errors with the current record', async () => {
    const current = {
      collection: 'todo.tasks',
      id: 'r1',
      payload: { v: 2 },
      rev: 2,
      seq: 5,
      deleted: false,
      updated_at: '2026-12-25T08:00:00.000Z',
      updated_by: 'admin',
    }
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async () =>
        jsonResponse(
          {
            error: {
              code: 'rev_mismatch',
              message: '记录已被其他客户端修改',
              details: { current_rev: 2 },
            },
            current,
          },
          409,
        ),
      ),
    )
    const error = (await apiFetch('/api/admin/collections/todo.tasks/records/r1', {
      method: 'PUT',
      body: { base_rev: 1, payload: {}, mutation_id: 'm-12345678' },
    }).catch((err) => err)) as ApiError
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(409)
    expect(error.code).toBe('rev_mismatch')
    expect(error.message).toBe('记录已被其他客户端修改')
    expect(error.current).toEqual(current)
    expect(error.isConflict).toBe(true)
    expect(errorMessage(error)).toBe('记录已被其他客户端修改')
  })

  it('captures Retry-After on 429 and handles non-JSON error bodies', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        jsonResponse(
          {
            error: {
              code: 'rate_limited',
              message: '登录失败次数过多，请在 30 秒后重试',
              details: { retry_after_seconds: 30 },
            },
          },
          429,
          { 'Retry-After': '30' },
        ),
      ),
    )
    const error = (await apiFetch('/api/admin/login', { method: 'POST', body: { password: 'x' } }).catch(
      (err) => err,
    )) as ApiError
    expect(error.status).toBe(429)
    expect(error.retryAfter).toBe(30)
    expect(error.details.retry_after_seconds).toBe(30)

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('bad gateway', { status: 502 })))
    const gateway = (await apiFetch('/api/admin/overview').catch((err) => err)) as ApiError
    expect(gateway.status).toBe(502)
    expect(gateway.code).toBe('http_error')
    expect(gateway.message).toContain('HTTP 502')
  })

  it('maps network failures to ApiError with status 0', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('fetch failed')))
    const error = (await apiFetch('/api/admin/overview').catch((err) => err)) as ApiError
    expect(error.status).toBe(0)
    expect(error.code).toBe('network_error')
    expect(error.message).toContain('无法连接本地服务')
  })

  it('notifies the unauthorized handler for session expiry but not for login/session probes', async () => {
    const handler = vi.fn()
    setUnauthorizedHandler(handler)
    const unauthorized = () =>
      jsonResponse({ error: { code: 'unauthorized', message: '会话过期', details: {} } }, 401)
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(unauthorized()))

    await apiFetch('/api/admin/overview').catch(() => undefined)
    expect(handler).toHaveBeenCalledTimes(1)

    await apiFetch('/api/admin/session').catch(() => undefined)
    await apiFetch('/api/admin/login', { method: 'POST', body: { password: 'x' } }).catch(() => undefined)
    expect(handler).toHaveBeenCalledTimes(1)
  })

  it('rethrows abort errors unchanged', async () => {
    const abortError = new DOMException('Aborted', 'AbortError')
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(abortError))
    await expect(apiFetch('/api/admin/overview')).rejects.toBe(abortError)
  })
})
