import { DataroostError } from './errors'
import type { ClientState, JsonValue, LocalRecord, OutboxMutation } from './types'

export const STATE_VERSION = 1
export const MAX_RECORD_ID_BYTES = 200

export function nowIso(): string {
  return new Date().toISOString()
}

export function cloneJson<T>(value: T): T {
  if (value === undefined) return value
  return JSON.parse(JSON.stringify(value)) as T
}

export function cloneState(state: ClientState): ClientState {
  if (typeof structuredClone === 'function') {
    try {
      return structuredClone(state)
    } catch {
      // fall through to JSON clone
    }
  }
  return JSON.parse(JSON.stringify(state)) as ClientState
}

export function emptyState(): ClientState {
  return {
    version: STATE_VERSION,
    records: {},
    outbox: [],
    cursors: {},
    meta: { editSeq: 0 },
  }
}

export function normalizeState(raw: ClientState | null | undefined): ClientState {
  if (!raw || typeof raw !== 'object') return emptyState()
  const state = emptyState()
  state.version = STATE_VERSION
  if (raw.records && typeof raw.records === 'object') {
    for (const [key, value] of Object.entries(raw.records)) {
      if (!value || typeof value !== 'object') continue
      if (typeof value.collection !== 'string' || typeof value.id !== 'string') continue
      state.records[key] = {
        collection: value.collection,
        id: value.id,
        payload: value.payload === undefined ? null : value.payload,
        deleted: Boolean(value.deleted),
        rev: Number.isFinite(value.rev) ? Number(value.rev) : 0,
        seq: Number.isFinite(value.seq) ? Number(value.seq) : 0,
        updated_at: typeof value.updated_at === 'string' ? value.updated_at : '',
        updated_by: typeof value.updated_by === 'string' ? value.updated_by : '',
        ...(value.pending ? { pending: true } : {}),
        ...(value.failed ? { failed: true } : {}),
        ...(typeof value.updated_locally_at === 'string'
          ? { updated_locally_at: value.updated_locally_at }
          : {}),
      }
    }
  }
  if (Array.isArray(raw.outbox)) {
    for (const item of raw.outbox) {
      if (!item || typeof item !== 'object') continue
      if (
        typeof item.mutation_id !== 'string' ||
        typeof item.collection !== 'string' ||
        typeof item.id !== 'string' ||
        (item.op !== 'put' && item.op !== 'delete')
      ) {
        continue
      }
      state.outbox.push({
        mutation_id: item.mutation_id,
        collection: item.collection,
        id: item.id,
        op: item.op,
        base_rev: Number.isFinite(item.base_rev) ? Number(item.base_rev) : 0,
        ...(item.op === 'put' ? { payload: item.payload === undefined ? null : item.payload } : {}),
        created_at: typeof item.created_at === 'string' ? item.created_at : '',
        local_edit_seq: Number.isFinite(item.local_edit_seq) ? Number(item.local_edit_seq) : 0,
        ...(item.failed ? { failed: true } : {}),
      })
    }
  }
  if (raw.cursors && typeof raw.cursors === 'object') {
    for (const [name, cursor] of Object.entries(raw.cursors)) {
      if (!cursor || typeof cursor !== 'object') continue
      state.cursors[name] = {
        since: Number.isFinite(cursor.since) ? Number(cursor.since) : 0,
        initialized: Boolean(cursor.initialized),
      }
    }
  }
  if (raw.meta && typeof raw.meta === 'object' && Number.isFinite(raw.meta.editSeq)) {
    state.meta.editSeq = Number(raw.meta.editSeq)
  }
  return state
}

export function recordKey(collection: string, id: string): string {
  return `${collection}\u0000${id}`
}

export function hasPendingMutation(state: ClientState, collection: string, id: string): boolean {
  return state.outbox.some((item) => item.collection === collection && item.id === id)
}

export function utf8ByteLength(text: string): number {
  if (typeof TextEncoder !== 'undefined') {
    return new TextEncoder().encode(text).length
  }
  let bytes = 0
  for (const char of text) {
    const code = char.codePointAt(0) as number
    if (code <= 0x7f) bytes += 1
    else if (code <= 0x7ff) bytes += 2
    else if (code <= 0xffff) bytes += 3
    else bytes += 4
  }
  return bytes
}

const CONTROL_RE = /[\u0000-\u001f\u007f-\u009f]/

export function isValidRecordId(id: string): boolean {
  if (typeof id !== 'string' || id.length === 0) return false
  if (id.includes('/')) return false
  if (CONTROL_RE.test(id)) return false
  if (utf8ByteLength(id) > MAX_RECORD_ID_BYTES) return false
  return true
}

export function assertValidRecordId(id: unknown): asserts id is string {
  if (typeof id !== 'string' || !isValidRecordId(id)) {
    throw new DataroostError(
      'invalid_id',
      `无效的记录 ID：必须为 1-200 UTF-8 字节，不含 '/' 和控制字符`,
      { id },
    )
  }
}

/** Validate and clone a JSON payload; rejects non-JSON types, NaN/Infinity and cycles. */
export function normalizePayload(value: unknown): JsonValue {
  validateJson(value, '$', new Set())
  return cloneJson(value) as JsonValue
}

function validateJson(value: unknown, path: string, active: Set<object>): void {
  if (value === null) return
  const type = typeof value
  if (type === 'string' || type === 'boolean') return
  if (type === 'number') {
    if (!Number.isFinite(value as number)) {
      throw new DataroostError('invalid_payload', `${path} 不是有限数字（不允许 NaN/Infinity）`)
    }
    return
  }
  if (type !== 'object') {
    throw new DataroostError('invalid_payload', `${path} 不是合法 JSON 值（${type}）`)
  }
  const objectValue = value as object
  if (active.has(objectValue)) {
    throw new DataroostError('invalid_payload', `${path} 存在循环引用，无法序列化为 JSON`)
  }
  active.add(objectValue)
  try {
    if (Array.isArray(objectValue)) {
      objectValue.forEach((item, index) => validateJson(item, `${path}[${index}]`, active))
      return
    }
    const proto = Object.getPrototypeOf(objectValue)
    if (proto !== Object.prototype && proto !== null) {
      throw new DataroostError('invalid_payload', `${path} 必须是普通对象或数组`)
    }
    for (const [key, item] of Object.entries(objectValue as Record<string, unknown>)) {
      validateJson(item, `${path}.${key}`, active)
    }
  } finally {
    active.delete(objectValue)
  }
}

/** Deterministic JSON serialization (sorted object keys) for equality checks. */
export function canonicalJson(value: JsonValue | undefined): string {
  if (value === undefined) return 'null'
  if (value === null || typeof value !== 'object') return JSON.stringify(value)
  if (Array.isArray(value)) {
    return `[${value.map((item) => canonicalJson(item)).join(',')}]`
  }
  const keys = Object.keys(value).sort()
  return `{${keys.map((key) => `${JSON.stringify(key)}:${canonicalJson(value[key])}`).join(',')}}`
}

export function jsonPayloadEqual(a: JsonValue | undefined, b: JsonValue | undefined): boolean {
  return canonicalJson(a) === canonicalJson(b)
}

export function bytesToBase64Url(bytes: Uint8Array): string {
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  const base64 = typeof btoa === 'function' ? btoa(binary) : Buffer.from(bytes).toString('base64')
  return base64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')
}

export function textBytes(text: string): Uint8Array {
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(text)
  return Uint8Array.from(Buffer.from(text, 'utf8'))
}

const KV_ENCODED_PREFIX = 'k_'
const KV_HASHED_PREFIX = 'h_'
const SHA256_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
])

function rotr(value: number, bits: number): number {
  return (value >>> bits) | (value << (32 - bits))
}

/** Small synchronous SHA-256 (used to derive fixed-length record IDs for very long keys). */
export function sha256Bytes(data: Uint8Array): Uint8Array {
  const bitLength = data.length * 8
  const paddedLength = (((data.length + 9 + 63) >> 6) << 6) >>> 0
  const padded = new Uint8Array(paddedLength)
  padded.set(data)
  padded[data.length] = 0x80
  const view = new DataView(padded.buffer)
  view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000), false)
  view.setUint32(paddedLength - 4, bitLength >>> 0, false)

  const hash = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ])
  const w = new Uint32Array(64)
  for (let offset = 0; offset < paddedLength; offset += 64) {
    for (let i = 0; i < 16; i += 1) {
      w[i] = view.getUint32(offset + i * 4, false)
    }
    for (let i = 16; i < 64; i += 1) {
      const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3)
      const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10)
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0
    }
    let [a, b, c, d, e, f, g, h] = hash
    for (let i = 0; i < 64; i += 1) {
      const s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)
      const ch = (e & f) ^ (~e & g)
      const temp1 = (h + s1 + ch + SHA256_K[i] + w[i]) >>> 0
      const s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)
      const maj = (a & b) ^ (a & c) ^ (b & c)
      const temp2 = (s0 + maj) >>> 0
      h = g
      g = f
      f = e
      e = (d + temp1) >>> 0
      d = c
      c = b
      b = a
      a = (temp1 + temp2) >>> 0
    }
    hash[0] = (hash[0] + a) >>> 0
    hash[1] = (hash[1] + b) >>> 0
    hash[2] = (hash[2] + c) >>> 0
    hash[3] = (hash[3] + d) >>> 0
    hash[4] = (hash[4] + e) >>> 0
    hash[5] = (hash[5] + f) >>> 0
    hash[6] = (hash[6] + g) >>> 0
    hash[7] = (hash[7] + h) >>> 0
  }
  const out = new Uint8Array(32)
  const outView = new DataView(out.buffer)
  for (let i = 0; i < 8; i += 1) outView.setUint32(i * 4, hash[i], false)
  return out
}

export interface EncodedKey {
  id: string
  wrapped: boolean
}

/** True for record IDs generated by encodeKvKey (need wrapper payload decoding). */
export function isEncodedKvId(id: string): boolean {
  return id.startsWith(KV_ENCODED_PREFIX) || id.startsWith(KV_HASHED_PREFIX)
}

/**
 * Map an arbitrary application key to a valid record ID.
 *
 * - Keys that are valid record IDs and do not start with the reserved `k_` /
 *   `h_` prefixes are used verbatim (payload = the string value).
 * - Other keys are wrapped in `{ $dr_key, value }` and use
 *   `k_` + base64url(UTF-8 key) when that fits within 200 bytes, otherwise a
 *   fixed-length `h_` + base64url(sha256(UTF-8 key)) identifier.
 */
export function encodeKvKey(key: string): EncodedKey {
  if (
    !key.startsWith(KV_ENCODED_PREFIX) &&
    !key.startsWith(KV_HASHED_PREFIX) &&
    isValidRecordId(key)
  ) {
    return { id: key, wrapped: false }
  }
  const bytes = textBytes(key)
  const encoded = KV_ENCODED_PREFIX + bytesToBase64Url(bytes)
  if (utf8ByteLength(encoded) <= MAX_RECORD_ID_BYTES) {
    return { id: encoded, wrapped: true }
  }
  return { id: KV_HASHED_PREFIX + bytesToBase64Url(sha256Bytes(bytes)), wrapped: true }
}

function randomBytes(length: number): Uint8Array {
  const bytes = new Uint8Array(length)
  const cryptoApi = (globalThis as { crypto?: Crypto }).crypto
  if (cryptoApi && typeof cryptoApi.getRandomValues === 'function') {
    cryptoApi.getRandomValues(bytes)
  } else {
    for (let i = 0; i < length; i += 1) bytes[i] = Math.floor(Math.random() * 256)
  }
  return bytes
}

function hex(bytes: Uint8Array): string {
  let out = ''
  for (const byte of bytes) out += byte.toString(16).padStart(2, '0')
  return out
}

/** Generate a server-valid idempotency key (m_ + 32 hex chars). */
export function makeMutationId(): string {
  return `m_${hex(randomBytes(16))}`
}

function randomSuffix(length = 5): string {
  return hex(randomBytes(3)).slice(0, length)
}

/** Cut a string so its UTF-8 encoding is at most maxBytes bytes, preserving code points. */
export function truncateUtf8(text: string, maxBytes: number): string {
  let result = ''
  let used = 0
  for (const char of text) {
    const size = utf8ByteLength(char)
    if (used + size > maxBytes) break
    result += char
    used += size
  }
  return result
}

export function makeConflictCopyId(originalId: string, existingIds: Set<string>): string {
  const base = truncateUtf8(originalId, 120) || 'record'
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const suffix = `~conflict~${Date.now().toString(36)}-${randomSuffix(5)}`
    const candidate = `${base}${suffix}`
    if (isValidRecordId(candidate) && !existingIds.has(candidate)) return candidate
  }
  // Extremely unlikely fallback: random-only id.
  for (let attempt = 0; attempt < 20; attempt += 1) {
    const candidate = `conflict-${Date.now().toString(36)}-${randomSuffix(8)}`
    if (isValidRecordId(candidate) && !existingIds.has(candidate)) return candidate
  }
  throw new DataroostError('internal_error', '无法生成唯一的冲突副本 ID')
}

export function toServerRecordPayload(record: LocalRecord): JsonValue {
  return record.deleted ? null : record.payload
}

export function outboxForCollection(state: ClientState, collection: string): OutboxMutation[] {
  return state.outbox.filter((item) => item.collection === collection)
}

export function recordsForCollection(state: ClientState, collection: string): LocalRecord[] {
  return Object.values(state.records).filter((record) => record.collection === collection)
}
