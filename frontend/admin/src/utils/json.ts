export type ParseResult = { ok: true; value: unknown } | { ok: false; message: string }

export function prettyJson(value: unknown): string {
  if (value === undefined) return 'null'
  return JSON.stringify(value, null, 2)
}

export function parseJsonText(text: string): ParseResult {
  if (!text.trim()) {
    return { ok: false, message: 'JSON 内容不能为空' }
  }
  try {
    return { ok: true, value: JSON.parse(text) }
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    return { ok: false, message: `JSON 解析失败：${message}` }
  }
}

export function jsonEqualText(a: string, b: string): boolean {
  return normalizeText(a) === normalizeText(b)
}

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map((item) => canonicalize(item))
  if (value !== null && typeof value === 'object') {
    const result: Record<string, unknown> = {}
    for (const key of Object.keys(value as Record<string, unknown>).sort()) {
      result[key] = canonicalize((value as Record<string, unknown>)[key])
    }
    return result
  }
  return value
}

function normalizeText(text: string): string {
  try {
    return JSON.stringify(canonicalize(JSON.parse(text)))
  } catch {
    return text
  }
}
