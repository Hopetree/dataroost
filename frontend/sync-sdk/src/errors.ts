export class DataroostError extends Error {
  readonly code: string
  readonly details: Record<string, unknown>

  constructor(code: string, message: string, details: Record<string, unknown> = {}) {
    super(message)
    this.name = 'DataroostError'
    this.code = code
    this.details = details
  }
}

export class DataroostHttpError extends DataroostError {
  readonly status: number
  readonly retryAfter: number | null
  readonly retryable: boolean

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
    retryAfter: number | null = null,
    retryable = false,
  ) {
    super(code, message, details)
    this.name = 'DataroostHttpError'
    this.status = status
    this.retryAfter = retryAfter
    this.retryable = retryable
  }
}

export class DataroostNetworkError extends DataroostError {
  readonly retryable: boolean

  constructor(code: 'network_error' | 'timeout', message: string, retryable = true) {
    super(code, message, {})
    this.name = 'DataroostNetworkError'
    this.retryable = retryable
  }
}

export function toDataroostError(error: unknown): DataroostError {
  if (error instanceof DataroostError) return error
  if (error instanceof Error) return new DataroostError('internal_error', error.message)
  return new DataroostError('internal_error', String(error))
}
