import { DataroostError, DataroostHttpError, DataroostNetworkError } from './errors'
import type {
  ChangesResponse,
  CollectionMode,
  MutationResult,
  ServerCollection,
  ServerMeta,
} from './types'

export const PROTOCOL_VERSION = 1
export const SDK_VERSION = __SDK_VERSION__

export interface TransportConfig {
  baseUrl: string
  token: string
  fetchImpl: typeof fetch
  timeoutMs: number
  maxRetries: number
  retryBaseDelayMs: number
}

export interface ChangesParams {
  since: number
  until?: number
  limit?: number
}

type QueryValue = string | number | boolean | undefined

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function buildUrl(
  baseUrl: string,
  path: string,
  query?: Record<string, QueryValue>,
): string {
  const base = baseUrl.replace(/\/+$/, '')
  let url = `${base}${path}`
  if (query) {
    const params: string[] = []
    for (const [key, value] of Object.entries(query)) {
      if (value === undefined) continue
      params.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`)
    }
    if (params.length > 0) url += `?${params.join('&')}`
  }
  return url
}

function parseJsonSafe(text: string): unknown {
  if (!text) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}

export class Transport {
  private readonly config: TransportConfig
  private meta: ServerMeta | null = null

  constructor(config: TransportConfig) {
    this.config = config
  }

  getMetaCached(): ServerMeta | null {
    return this.meta
  }

  async ensureMeta(): Promise<ServerMeta> {
    if (!this.meta) return this.fetchMeta()
    return this.meta
  }

  /** Always request fresh server metadata (updating the cached head/limits). */
  async fetchMeta(): Promise<ServerMeta> {
    const meta = await this.request<ServerMeta>('GET', '/api/v1/meta')
    if (!meta || meta.protocol_version !== PROTOCOL_VERSION) {
      throw new DataroostError(
        'protocol_mismatch',
        `服务端同步协议版本 ${meta?.protocol_version ?? 'unknown'} 与 SDK 支持的协议版本 ${PROTOCOL_VERSION} 不兼容`,
        { server_protocol: meta?.protocol_version ?? null, sdk_protocol: PROTOCOL_VERSION },
      )
    }
    this.meta = meta
    return meta
  }

  limits(): {
    maxBatchItems: number
    pullPageSize: number
  } {
    const limits = this.meta?.limits ?? {}
    const maxBatchItems = Math.max(1, Math.min(100, limits.max_batch_items ?? 100))
    const pageMax = Math.max(1, limits.pull_page_size_max ?? 1000)
    const pageDefault = Math.max(1, limits.pull_page_size ?? 500)
    return { maxBatchItems, pullPageSize: Math.min(pageMax, pageDefault) }
  }

  async putCollection(name: string, mode: CollectionMode): Promise<ServerCollection> {
    const data = await this.request<{ collection: ServerCollection }>(
      'PUT',
      `/api/v1/collections/${encodeURIComponent(name)}`,
      { body: { mode } },
    )
    return data.collection
  }

  async getChanges(name: string, params: ChangesParams): Promise<ChangesResponse> {
    return this.request<ChangesResponse>(
      'GET',
      `/api/v1/collections/${encodeURIComponent(name)}/changes`,
      {
        query: {
          since: params.since,
          until: params.until,
          limit: params.limit,
        },
      },
    )
  }

  async batch(mutations: unknown[]): Promise<MutationResult[]> {
    const data = await this.request<{ results: MutationResult[] }>('POST', '/api/v1/batch', {
      body: { mutations },
    })
    return data.results ?? []
  }

  private async request<T>(
    method: string,
    path: string,
    options: { body?: unknown; query?: Record<string, QueryValue> } = {},
  ): Promise<T> {
    const url = buildUrl(this.config.baseUrl, path, options.query)
    const headers: Record<string, string> = {
      Accept: 'application/json',
      Authorization: `Bearer ${this.config.token}`,
      'X-Dataroost-SDK': SDK_VERSION,
    }
    let body: string | undefined
    if (options.body !== undefined) {
      headers['Content-Type'] = 'application/json'
      body = JSON.stringify(options.body)
    }

    const totalAttempts = Math.max(0, this.config.maxRetries) + 1
    let lastError: DataroostError | null = null

    for (let attempt = 0; attempt < totalAttempts; attempt += 1) {
      if (attempt > 0) {
        await sleep(this.retryDelay(attempt, lastError))
      }
      let response: Response
      try {
        response = await this.fetchWithTimeout(url, { method, headers, body })
      } catch (error) {
        if (error instanceof DataroostNetworkError) {
          lastError = error
          if (!error.retryable || attempt + 1 >= totalAttempts) throw error
          continue
        }
        lastError = new DataroostNetworkError('network_error', '网络请求失败', true)
        if (attempt + 1 >= totalAttempts) throw lastError
        continue
      }

      const text = await response.text()
      const payload = parseJsonSafe(text) as
        | { error?: { code?: string; message?: string; details?: Record<string, unknown> } }
        | null
        | T

      if (response.ok) {
        return (payload ?? null) as T
      }

      const envelope = payload as {
        error?: { code?: string; message?: string; details?: Record<string, unknown> }
      } | null
      const status = response.status
      const retryAfterHeader = response.headers.get('retry-after')
      const parsedRetryAfter = retryAfterHeader ? Number(retryAfterHeader) : NaN
      const retryAfter = Number.isFinite(parsedRetryAfter) ? parsedRetryAfter : null
      const retryable = status === 429 || status >= 500
      const httpError = new DataroostHttpError(
        status,
        envelope?.error?.code ?? `http_${status}`,
        envelope?.error?.message ?? `请求失败（HTTP ${status}）`,
        envelope?.error?.details ?? {},
        retryAfter,
        retryable,
      )
      lastError = httpError
      if (retryable && attempt + 1 < totalAttempts) {
        if (retryAfter !== null) await sleep(Math.min(retryAfter * 1000, 10_000))
        continue
      }
      throw httpError
    }

    throw lastError ?? new DataroostError('internal_error', '请求失败')
  }

  private retryDelay(attempt: number, lastError: DataroostError | null): number {
    const base = Math.max(0, this.config.retryBaseDelayMs)
    if (lastError instanceof DataroostHttpError && lastError.retryAfter !== null) {
      return Math.min(lastError.retryAfter * 1000, 10_000)
    }
    return base * Math.pow(2, attempt - 1)
  }

  private async fetchWithTimeout(
    url: string,
    init: { method: string; headers: Record<string, string>; body?: string },
  ): Promise<Response> {
    const controller =
      typeof AbortController !== 'undefined' ? new AbortController() : undefined
    const timeoutMs = this.config.timeoutMs
    let timer: ReturnType<typeof setTimeout> | undefined
    let timedOut = false
    if (controller && timeoutMs > 0) {
      timer = setTimeout(() => {
        timedOut = true
        controller.abort()
      }, timeoutMs)
    }
    try {
      const response = await this.config.fetchImpl(url, {
        method: init.method,
        headers: init.headers,
        body: init.body,
        signal: controller?.signal,
      })
      return response
    } catch (error) {
      if (timedOut) {
        throw new DataroostNetworkError('timeout', `请求超时（${timeoutMs}ms）`, true)
      }
      if (error instanceof DataroostError) throw error
      throw new DataroostNetworkError('network_error', '无法连接 dataroost 服务', true)
    } finally {
      if (timer !== undefined) clearTimeout(timer)
    }
  }
}
