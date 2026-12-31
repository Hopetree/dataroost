import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import {
  bytesToBase64Url,
  canonicalJson,
  encodeKvKey,
  isValidRecordId,
  makeConflictCopyId,
  makeMutationId,
  normalizePayload,
  normalizeState,
  sha256Bytes,
  textBytes,
  utf8ByteLength,
} from '../src/state'

describe('state helpers', () => {
  it('computes SHA-256 correctly (used for very long encoded keys)', () => {
    for (const sample of ['', 'abc', '中文-😀', 'x'.repeat(500)]) {
      const expected = createHash('sha256').update(sample, 'utf8').digest('hex')
      const actual = Buffer.from(sha256Bytes(textBytes(sample))).toString('hex')
      expect(actual).toBe(expected)
    }
    const b64 = bytesToBase64Url(sha256Bytes(textBytes('abc')))
    expect(b64).toBe(createHash('sha256').update('abc').digest('base64url'))
  })

  it('matches official FIPS 180-4 / NIST SHA-256 test vectors', () => {
    const vectors: Array<[string, string]> = [
      [
        '',
        'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
      ],
      [
        'abc',
        'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
      ],
      [
        'abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq',
        '248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1',
      ],
      [
        'abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu',
        'cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1',
      ],
      [
        'a'.repeat(1_000_000),
        'cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0',
      ],
    ]
    for (const [input, expected] of vectors) {
      const actual = Buffer.from(sha256Bytes(textBytes(input))).toString('hex')
      expect(actual, `sha256(${input.length} chars)`).toBe(expected)
    }
  })

  it('encodes KV keys transparently and stays within the 200-byte record id limit', () => {
    expect(encodeKvKey('theme')).toEqual({ id: 'theme', wrapped: false })
    expect(encodeKvKey('中文键')).toEqual({ id: '中文键', wrapped: false })
    expect(encodeKvKey('中文/键')).toMatchObject({ wrapped: true })
    expect(encodeKvKey('a/b').id.startsWith('k_')).toBe(true)
    expect(encodeKvKey('k_literal')).toMatchObject({ wrapped: true })
    expect(encodeKvKey('h_literal')).toMatchObject({ wrapped: true })

    const longKey = 'long-key-' + '中'.repeat(100)
    const encodedLong = encodeKvKey(longKey)
    expect(encodedLong.wrapped).toBe(true)
    expect(encodedLong.id.startsWith('h_')).toBe(true)
    expect(utf8ByteLength(encodedLong.id)).toBeLessThanOrEqual(200)
    expect(isValidRecordId(encodedLong.id)).toBe(true)
    // Deterministic.
    expect(encodeKvKey(longKey).id).toBe(encodedLong.id)
    // Different long keys do not collide.
    expect(encodeKvKey(longKey + 'x').id).not.toBe(encodedLong.id)
  })

  it('validates record ids', () => {
    expect(isValidRecordId('task-1')).toBe(true)
    expect(isValidRecordId('中文 id.with~chars')).toBe(true)
    expect(isValidRecordId('')).toBe(false)
    expect(isValidRecordId('a/b')).toBe(false)
    expect(isValidRecordId('a\nb')).toBe(false)
    expect(isValidRecordId('a\x7fb')).toBe(false)
    expect(isValidRecordId('x'.repeat(201))).toBe(false)
    expect(isValidRecordId('中'.repeat(67))).toBe(false) // 201 bytes
    expect(isValidRecordId('中'.repeat(66))).toBe(true) // 198 bytes
  })

  it('normalizes payloads and rejects non-JSON values', () => {
    expect(normalizePayload({ a: [1, 'two', null, { b: true }] })).toEqual({
      a: [1, 'two', null, { b: true }],
    })
    expect(() => normalizePayload(Number.NaN)).toThrowError(/有限数字/)
    expect(() => normalizePayload(Number.POSITIVE_INFINITY)).toThrowError(/有限数字/)
    expect(() => normalizePayload(undefined)).toThrowError(/不是合法 JSON/)
    expect(() => normalizePayload(() => 1)).toThrowError(/不是合法 JSON/)
    expect(() => normalizePayload(new Date())).toThrowError(/普通对象/)
    const cyclic: Record<string, unknown> = {}
    cyclic.self = cyclic
    expect(() => normalizePayload(cyclic)).toThrowError(/循环引用/)
  })

  it('produces canonical JSON independent of key order', () => {
    expect(canonicalJson({ b: 1, a: { d: 2, c: [3, { y: 1, x: 2 }] } })).toBe(
      canonicalJson({ a: { c: [3, { x: 2, y: 1 }], d: 2 }, b: 1 }),
    )
    expect(canonicalJson(null)).toBe('null')
    expect(canonicalJson('x')).toBe('"x"')
  })

  it('generates valid mutation ids and unique conflict copy ids', () => {
    const mid = makeMutationId()
    expect(mid).toMatch(/^m_[0-9a-f]{32}$/)
    expect(mid).not.toBe(makeMutationId())

    const existing = new Set<string>()
    const original = '任务/'.replace('/', '') + '-'.repeat(190)
    const copy = makeConflictCopyId(original, existing)
    expect(isValidRecordId(copy)).toBe(true)
    expect(utf8ByteLength(copy)).toBeLessThanOrEqual(200)
    expect(copy).not.toBe(original)
    existing.add(copy)
    const second = makeConflictCopyId(original, existing)
    expect(second).not.toBe(copy)
  })

  it('normalizes legacy or partial persisted state safely', () => {
    expect(normalizeState(null)).toEqual({
      version: 1,
      records: {},
      outbox: [],
      cursors: {},
      meta: { editSeq: 0 },
    })
    const state = normalizeState({
      version: 1,
      records: {
        bad: { foo: 'bar' } as never,
        'c\u0000x': {
          collection: 'c',
          id: 'x',
          payload: undefined as never,
          deleted: 0 as never,
          rev: '3' as never,
          seq: 2,
          updated_at: '',
          updated_by: '',
          pending: true,
        },
      },
      outbox: [
        { mutation_id: 'm1', collection: 'c', id: 'x', op: 'bad' } as never,
        { mutation_id: 'm2', collection: 'c', id: 'x', op: 'put', base_rev: 1, payload: { v: 1 } },
      ],
      cursors: { c: { since: 2, initialized: true }, invalid: null as never },
      meta: { editSeq: 7 },
    })
    expect(Object.keys(state.records)).toEqual(['c\u0000x'])
    expect(state.records['c\u0000x']).toMatchObject({
      payload: null,
      deleted: false,
      rev: 0,
      pending: true,
    })
    expect(state.outbox).toHaveLength(1)
    expect(state.outbox[0].mutation_id).toBe('m2')
    expect(state.cursors.c).toEqual({ since: 2, initialized: true })
    expect(state.meta.editSeq).toBe(7)
  })
})
