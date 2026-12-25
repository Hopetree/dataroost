/**
 * Generate an idempotency key that satisfies the server rule:
 * 8-64 characters from [A-Za-z0-9._:-]. Reuse the same value for retries of
 * the same logical edit.
 */
export function newMutationId(): string {
  const cryptoApi = globalThis.crypto
  if (cryptoApi && typeof cryptoApi.randomUUID === 'function') {
    return cryptoApi.randomUUID()
  }
  const random = Math.random().toString(36).slice(2, 12)
  return `m-${Date.now().toString(36)}-${random}`
}
