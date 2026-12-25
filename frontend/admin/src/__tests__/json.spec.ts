import { describe, expect, it } from 'vitest'
import { jsonEqualText, parseJsonText, prettyJson } from '@/utils/json'
import { newMutationId } from '@/utils/mutation'

describe('JSON helpers', () => {
  it('pretty prints values with two-space indentation', () => {
    expect(prettyJson({ a: 1, b: [true, null] })).toBe('{\n  "a": 1,\n  "b": [\n    true,\n    null\n  ]\n}')
    expect(prettyJson(undefined)).toBe('null')
  })

  it('parses JSON and reports friendly errors', () => {
    expect(parseJsonText('{"ok": true}')).toEqual({ ok: true, value: { ok: true } })
    expect(parseJsonText('')).toMatchObject({ ok: false })
    expect(parseJsonText('   ')).toEqual({ ok: false, message: 'JSON 内容不能为空' })
    const invalid = parseJsonText('{bad}')
    expect(invalid.ok).toBe(false)
    if (!invalid.ok) expect(invalid.message).toContain('JSON 解析失败')
  })

  it('compares JSON text semantically (whitespace and key order insensitive)', () => {
    expect(jsonEqualText('{"a":1,"b":2}', '{\n  "b": 2,\n  "a": 1\n}')).toBe(true)
    expect(jsonEqualText('{"a":1}', '{"a":2}')).toBe(false)
    expect(jsonEqualText('not json', 'not json')).toBe(true)
    expect(jsonEqualText('not json', 'other')).toBe(false)
  })
})

describe('newMutationId', () => {
  it('produces server-valid unique idempotency keys', () => {
    const ids = new Set<string>()
    for (let i = 0; i < 50; i += 1) {
      const id = newMutationId()
      expect(id).toMatch(/^[A-Za-z0-9._:-]{8,64}$/)
      ids.add(id)
    }
    expect(ids.size).toBe(50)
  })

  it('falls back when crypto.randomUUID is unavailable', () => {
    const original = globalThis.crypto
    Object.defineProperty(globalThis, 'crypto', { value: {}, configurable: true })
    try {
      const id = newMutationId()
      expect(id).toMatch(/^[A-Za-z0-9._:-]{8,64}$/)
    } finally {
      Object.defineProperty(globalThis, 'crypto', { value: original, configurable: true })
    }
  })
})
