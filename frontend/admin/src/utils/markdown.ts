/**
 * Lightweight, safe Markdown parser for AI assistant messages.
 *
 * The parser never returns raw HTML: everything is parsed into a small AST
 * which the Vue renderer turns into text nodes and whitelisted elements, so
 * model output can never inject markup, scripts or event handlers. Links are
 * restricted to absolute http(s) URLs.
 */

export type MarkdownInline =
  | { type: 'text'; text: string }
  | { type: 'code'; text: string }
  | { type: 'strong'; children: MarkdownInline[] }
  | { type: 'em'; children: MarkdownInline[] }
  | { type: 'del'; children: MarkdownInline[] }
  | { type: 'link'; href: string; children: MarkdownInline[] }
  | { type: 'br' }

export type TableAlign = 'left' | 'center' | 'right' | null

export interface MarkdownListItem {
  inline: MarkdownInline[]
  children: MarkdownBlock[]
}

export type MarkdownBlock =
  | { type: 'paragraph'; inline: MarkdownInline[] }
  | { type: 'heading'; level: number; inline: MarkdownInline[] }
  | { type: 'code'; lang: string; text: string }
  | { type: 'blockquote'; blocks: MarkdownBlock[] }
  | { type: 'list'; ordered: boolean; start: number; items: MarkdownListItem[] }
  | { type: 'table'; align: TableAlign[]; headers: MarkdownInline[][]; rows: MarkdownInline[][][] }
  | { type: 'hr' }

interface LinkMatch {
  label: string
  url: string
  end: number
}

interface ListMarker {
  indent: number
  ordered: boolean
  start: number
  content: string
}

const SAFE_URL_PATTERN = /^https?:\/\//i
const CONTROL_OR_SPACE_PATTERN = /[\u0000-\u001f\u007f\s]/

export function sanitizeHref(raw: string): string | null {
  const value = raw.trim()
  if (!value || CONTROL_OR_SPACE_PATTERN.test(value) || !SAFE_URL_PATTERN.test(value)) {
    return null
  }
  try {
    const parsed = new URL(value)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return null
    return parsed.href
  } catch {
    return null
  }
}

function matchLink(input: string, start: number): LinkMatch | null {
  if (input[start] !== '[') return null
  const match = /^\[([^\]\n]+)\]\(([^)\s]+)\)/.exec(input.slice(start))
  if (!match) return null
  return { label: match[1], url: match[2], end: start + match[0].length }
}

function findClosing(input: string, from: number, marker: string, underscoreBoundary: boolean): number {
  let index = from
  while (index < input.length) {
    const found = input.indexOf(marker, index)
    if (found === -1) return -1
    if (!underscoreBoundary) return found
    const after = found + marker.length < input.length ? input[found + marker.length] : ''
    if (!/[A-Za-z0-9]/.test(after)) return found
    index = found + marker.length
  }
  return -1
}

export function parseInline(input: string, allowLinks = true): MarkdownInline[] {
  const tokens: MarkdownInline[] = []
  let buffer = ''
  let index = 0

  const flush = (): void => {
    if (buffer) {
      tokens.push({ type: 'text', text: buffer })
      buffer = ''
    }
  }

  while (index < input.length) {
    const ch = input[index]

    if (ch === '\\' && index + 1 < input.length) {
      buffer += input[index + 1]
      index += 2
      continue
    }

    if (ch === '\n') {
      flush()
      tokens.push({ type: 'br' })
      index += 1
      continue
    }

    if (ch === '`') {
      let run = 1
      while (input[index + run] === '`') run += 1
      const marker = '`'.repeat(run)
      const end = input.indexOf(marker, index + run)
      if (end !== -1) {
        flush()
        let code = input.slice(index + run, end).replace(/\n/g, ' ')
        if (code.length >= 2 && code.startsWith(' ') && code.endsWith(' ') && code.trim() !== '') {
          code = code.slice(1, -1)
        }
        tokens.push({ type: 'code', text: code })
        index = end + run
        continue
      }
    }

    if (allowLinks && ch === '!' && input[index + 1] === '[') {
      const image = matchLink(input, index + 1)
      if (image) {
        flush()
        tokens.push({ type: 'text', text: input.slice(index, image.end) })
        index = image.end
        continue
      }
    }

    if (allowLinks && ch === '[') {
      const link = matchLink(input, index)
      if (link) {
        const href = sanitizeHref(link.url)
        if (href) {
          flush()
          tokens.push({
            type: 'link',
            href,
            children: parseInline(link.label, false),
          })
          index = link.end
          continue
        }
      }
    }

    if ((ch === '*' || ch === '_') && input[index + 1] === ch) {
      const marker = ch + ch
      const boundary = ch === '_'
      if (!boundary || !/[A-Za-z0-9]/.test(input[index - 1] ?? '')) {
        const end = findClosing(input, index + 2, marker, boundary)
        if (end > index + 2) {
          flush()
          tokens.push({
            type: 'strong',
            children: parseInline(input.slice(index + 2, end), allowLinks),
          })
          index = end + 2
          continue
        }
      }
    }

    if (ch === '~' && input[index + 1] === '~') {
      const end = findClosing(input, index + 2, '~~', false)
      if (end > index + 2) {
        flush()
        tokens.push({
          type: 'del',
          children: parseInline(input.slice(index + 2, end), allowLinks),
        })
        index = end + 2
        continue
      }
    }

    if (ch === '*' || ch === '_') {
      const boundary = ch === '_'
      if (!boundary || !/[A-Za-z0-9]/.test(input[index - 1] ?? '')) {
        const end = findClosing(input, index + 1, ch, boundary)
        if (end > index + 1) {
          flush()
          tokens.push({
            type: 'em',
            children: parseInline(input.slice(index + 1, end), allowLinks),
          })
          index = end + 1
          continue
        }
      }
    }

    buffer += ch
    index += 1
  }

  flush()
  return tokens
}

function isBlank(line: string): boolean {
  return line.trim() === ''
}

function isFenceStart(line: string): { marker: string; lang: string } | null {
  const match = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line)
  if (!match) return null
  const marker = match[1]
  return { marker, lang: match[2].trim().split(/\s+/)[0] ?? '' }
}

function isFenceEnd(line: string, marker: string): boolean {
  const trimmed = line.trim()
  if (!trimmed.startsWith(marker[0].repeat(marker.length))) return false
  return new RegExp(`^ {0,3}${marker[0] === '`' ? '`' : '~'}{${marker.length},}\\s*$`).test(line)
}

function matchHeading(line: string): { level: number; text: string } | null {
  const match = /^ {0,3}(#{1,6})(?:\s+(.*?))?\s*#*\s*$/.exec(line)
  if (!match) return null
  return { level: match[1].length, text: (match[2] ?? '').trim() }
}

function isHr(line: string): boolean {
  const compact = line.trim().replace(/\s+/g, '')
  return /^(?:-{3,}|\*{3,}|_{3,})$/.test(compact)
}

function matchQuote(line: string): string | null {
  const match = /^ {0,3}>\s?(.*)$/.exec(line)
  return match ? match[1] : null
}

function matchListMarker(line: string): ListMarker | null {
  const match = /^(\s*)([-+*]|\d+[.)])\s+(.*)$/.exec(line)
  if (!match) return null
  const ordered = /^\d/.test(match[2])
  const start = ordered ? Number.parseInt(match[2], 10) : 1
  return {
    indent: match[1].length,
    ordered,
    start,
    content: match[3],
  }
}

function splitTableRow(line: string): string[] {
  let value = line.trim()
  if (value.startsWith('|')) value = value.slice(1)
  if (value.endsWith('|')) value = value.slice(0, -1)
  return value.split('|').map((cell) => cell.trim())
}

function parseTableSeparator(line: string): TableAlign[] | null {
  if (!line.includes('|')) return null
  const cells = splitTableRow(line)
  if (cells.length === 0) return null
  const align: TableAlign[] = []
  for (const cell of cells) {
    if (!/^:?-{3,}:?$/.test(cell)) return null
    if (cell.startsWith(':') && cell.endsWith(':')) align.push('center')
    else if (cell.endsWith(':')) align.push('right')
    else if (cell.startsWith(':')) align.push('left')
    else align.push(null)
  }
  return align
}

function isTableHeader(lines: string[], index: number): boolean {
  if (index + 1 >= lines.length || !lines[index].includes('|')) return false
  const align = parseTableSeparator(lines[index + 1])
  if (!align) return false
  return splitTableRow(lines[index]).length === align.length
}

function isBlockStart(lines: string[], index: number): boolean {
  const line = lines[index]
  return (
    isFenceStart(line) !== null ||
    matchHeading(line) !== null ||
    isHr(line) ||
    matchQuote(line) !== null ||
    matchListMarker(line) !== null ||
    isTableHeader(lines, index)
  )
}

function parseList(lines: string[], start: number): { block: MarkdownBlock; next: number } {
  const first = matchListMarker(lines[start])
  if (!first) {
    return {
      block: { type: 'paragraph', inline: parseInline(lines[start]) },
      next: start + 1,
    }
  }
  const baseIndent = first.indent
  const ordered = first.ordered
  const items: MarkdownListItem[] = []
  let index = start

  while (index < lines.length) {
    const marker = matchListMarker(lines[index])
    if (!marker || marker.indent !== baseIndent || marker.ordered !== ordered) break
    const contentLines = [marker.content]
    const childLines: string[] = []
    index += 1

    while (index < lines.length) {
      const line = lines[index]
      if (isBlank(line)) {
        let lookahead = index + 1
        while (lookahead < lines.length && isBlank(lines[lookahead])) lookahead += 1
        if (lookahead >= lines.length) {
          index = lookahead
          break
        }
        const nextLine = lines[lookahead]
        const nextMarker = matchListMarker(nextLine)
        const nextIndent = nextLine.length - nextLine.trimStart().length
        const nextItemSame =
          nextMarker !== null && nextMarker.indent === baseIndent && nextMarker.ordered === ordered
        if (nextItemSame || nextIndent > baseIndent) {
          index = lookahead
          continue
        }
        break
      }
      const nextMarker = matchListMarker(line)
      const indent = line.length - line.trimStart().length
      if (nextMarker && nextMarker.indent <= baseIndent) break
      if (indent > baseIndent) {
        const strip = Math.min(indent, baseIndent + 2)
        childLines.push(line.slice(strip))
        index += 1
        continue
      }
      if (!isBlockStart(lines, index)) {
        contentLines.push(line.trim())
        index += 1
        continue
      }
      break
    }

    const children = childLines.some((line) => !isBlank(line))
      ? parseMarkdown(childLines.join('\n'))
      : []
    items.push({ inline: parseInline(contentLines.join('\n')), children })

    if (index < lines.length) {
      const nextMarker = matchListMarker(lines[index])
      if (!nextMarker || nextMarker.indent !== baseIndent || nextMarker.ordered !== ordered) {
        break
      }
    }
  }

  return {
    block: { type: 'list', ordered, start: first.start, items },
    next: index,
  }
}

export function parseMarkdown(input: string): MarkdownBlock[] {
  const normalized = input.replace(/\r\n?/g, '\n')
  const lines = normalized.split('\n')
  const blocks: MarkdownBlock[] = []
  let index = 0

  while (index < lines.length) {
    const line = lines[index]

    if (isBlank(line)) {
      index += 1
      continue
    }

    const fence = isFenceStart(line)
    if (fence) {
      const codeLines: string[] = []
      index += 1
      while (index < lines.length && !isFenceEnd(lines[index], fence.marker)) {
        codeLines.push(lines[index])
        index += 1
      }
      if (index < lines.length) index += 1
      blocks.push({ type: 'code', lang: fence.lang, text: codeLines.join('\n') })
      continue
    }

    const heading = matchHeading(line)
    if (heading) {
      blocks.push({ type: 'heading', level: heading.level, inline: parseInline(heading.text) })
      index += 1
      continue
    }

    if (isHr(line)) {
      blocks.push({ type: 'hr' })
      index += 1
      continue
    }

    if (matchQuote(line) !== null) {
      const quoteLines: string[] = []
      while (index < lines.length) {
        const quoted = matchQuote(lines[index])
        if (quoted === null) break
        quoteLines.push(quoted)
        index += 1
      }
      blocks.push({ type: 'blockquote', blocks: parseMarkdown(quoteLines.join('\n')) })
      continue
    }

    if (isTableHeader(lines, index)) {
      const headers = splitTableRow(line).map((cell) => parseInline(cell))
      const align = parseTableSeparator(lines[index + 1]) ?? []
      index += 2
      const rows: MarkdownInline[][][] = []
      while (index < lines.length && !isBlank(lines[index]) && lines[index].includes('|')) {
        const cells = splitTableRow(lines[index])
        const normalizedCells = Array.from({ length: headers.length }, (_, cellIndex) => cells[cellIndex] ?? '')
        rows.push(normalizedCells.map((cell) => parseInline(cell)))
        index += 1
      }
      blocks.push({ type: 'table', align, headers, rows })
      continue
    }

    if (matchListMarker(line)) {
      const parsed = parseList(lines, index)
      blocks.push(parsed.block)
      index = parsed.next
      continue
    }

    const paragraphLines: string[] = []
    while (index < lines.length && !isBlank(lines[index]) && !isBlockStart(lines, index)) {
      paragraphLines.push(lines[index])
      index += 1
    }
    if (paragraphLines.length > 0) {
      blocks.push({ type: 'paragraph', inline: parseInline(paragraphLines.join('\n')) })
    } else {
      blocks.push({ type: 'paragraph', inline: parseInline(lines[index]) })
      index += 1
    }
  }

  return blocks
}
