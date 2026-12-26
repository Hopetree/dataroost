import { mount } from '@vue/test-utils'
import { describe, expect, it } from 'vitest'
import AiMarkdown from '@/components/AiMarkdown.vue'
import {
  parseInline,
  parseMarkdown,
  sanitizeHref,
  type MarkdownBlock,
  type MarkdownInline,
} from '@/utils/markdown'

function inlineText(tokens: MarkdownInline[]): string {
  return tokens
    .map((token) => {
      if (token.type === 'text' || token.type === 'code') return token.text
      if (token.type === 'br') return '\n'
      if (token.type === 'link' || token.type === 'strong' || token.type === 'em' || token.type === 'del') {
        return inlineText(token.children)
      }
      return ''
    })
    .join('')
}

function findBlock<T extends MarkdownBlock['type']>(
  blocks: MarkdownBlock[],
  type: T,
): Extract<MarkdownBlock, { type: T }> | undefined {
  return blocks.find((block): block is Extract<MarkdownBlock, { type: T }> => block.type === type)
}

describe('safe markdown parser', () => {
  it('parses common block elements including nested lists, tables and code fences', () => {
    const source = [
      '# 标题',
      '',
      '第一行',
      '第二行',
      '',
      '- 项目一',
      '- **项目二**',
      '  - 子项',
      '',
      '1. 第一',
      '2. 第二',
      '',
      '```ts',
      'const x = 1 < 2',
      '```',
      '',
      '> 引用内容',
      '',
      '| A | B |',
      '| :--- | ---: |',
      '| 1 | 2 |',
      '',
      '---',
    ].join('\n')
    const blocks = parseMarkdown(source)
    expect(blocks.map((block) => block.type)).toEqual([
      'heading',
      'paragraph',
      'list',
      'list',
      'code',
      'blockquote',
      'table',
      'hr',
    ])

    const heading = findBlock(blocks, 'heading')
    expect(heading?.level).toBe(1)
    expect(heading ? inlineText(heading.inline) : '').toBe('标题')

    const paragraph = findBlock(blocks, 'paragraph')
    expect(paragraph ? inlineText(paragraph.inline) : '').toBe('第一行\n第二行')
    expect(paragraph?.inline.some((token) => token.type === 'br')).toBe(true)

    const unordered = findBlock(blocks, 'list')
    expect(unordered?.ordered).toBe(false)
    expect(unordered?.items).toHaveLength(2)
    expect(unordered ? inlineText(unordered.items[0].inline) : '').toBe('项目一')
    expect(unordered?.items[1].inline.some((token) => token.type === 'strong')).toBe(true)
    expect(unordered?.items[1].children[0]?.type).toBe('list')

    const code = findBlock(blocks, 'code')
    expect(code).toMatchObject({ lang: 'ts', text: 'const x = 1 < 2' })

    const quote = findBlock(blocks, 'blockquote')
    expect(quote?.blocks[0]?.type).toBe('paragraph')

    const table = findBlock(blocks, 'table')
    expect(table?.align).toEqual(['left', 'right'])
    expect(table?.headers).toHaveLength(2)
    expect(table?.rows).toHaveLength(1)
    expect(table?.rows[0][1] ? inlineText(table.rows[0][1]) : '').toBe('2')
  })

  it('parses inline formatting and keeps raw HTML as plain text tokens', () => {
    const tokens = parseInline(
      '**粗体** *斜体* _下划线_ ~~删除~~ `code` [链接](https://example.com/a) <script>alert(1)</script>',
    )
    expect(tokens.some((token) => token.type === 'strong')).toBe(true)
    expect(tokens.some((token) => token.type === 'em')).toBe(true)
    expect(tokens.some((token) => token.type === 'del')).toBe(true)
    expect(tokens.some((token) => token.type === 'code')).toBe(true)
    const link = tokens.find((token) => token.type === 'link')
    expect(link && link.type === 'link' ? link.href : '').toBe('https://example.com/a')
    expect(inlineText(tokens)).toContain('<script>alert(1)</script>')
    expect(tokens.some((token) => token.type === 'text' && token.text.includes('<script>'))).toBe(true)
  })

  it('sanitizes links to absolute http(s) URLs only', () => {
    expect(sanitizeHref('https://example.com/path?q=1')).toBe('https://example.com/path?q=1')
    expect(sanitizeHref('http://127.0.0.1:8000/v1')).toBe('http://127.0.0.1:8000/v1')
    expect(sanitizeHref('https://example.com')).toBe('https://example.com/')
    for (const bad of [
      'javascript:alert(1)',
      'data:text/html,<script>alert(1)</script>',
      'file:///etc/passwd',
      '//evil.example/path',
      '/relative/path',
      'https://example.com/a b',
      'java\nscript:alert(1)',
    ]) {
      expect(sanitizeHref(bad)).toBeNull()
      expect(parseInline(`[x](${bad})`).some((token) => token.type === 'link')).toBe(false)
    }
    // Image syntax is intentionally not rendered as an image or link.
    const imageTokens = parseInline('![alt](https://evil.example/x.png)')
    expect(imageTokens.some((token) => token.type === 'link')).toBe(false)
    expect(inlineText(imageTokens)).toBe('![alt](https://evil.example/x.png)')
  })
})

describe('AiMarkdown component', () => {
  it('renders whitelisted elements and never injects raw HTML or unsafe links', () => {
    const content = [
      '# 标题',
      '',
      '**粗体** 和 [安全](https://example.com) [危险](javascript:alert(1))',
      '',
      '<script>alert(1)</script>',
      '',
      '![远程图片](https://evil.example/x.png)',
      '',
      '```js',
      'const x = 1 < 2',
      '```',
    ].join('\n')
    const wrapper = mount(AiMarkdown, { props: { content } })
    expect(wrapper.find('h1').text()).toBe('标题')
    expect(wrapper.find('strong').text()).toBe('粗体')
    const links = wrapper.findAll('a')
    expect(links).toHaveLength(1)
    expect(links[0].attributes()).toMatchObject({
      href: 'https://example.com/',
      target: '_blank',
      rel: 'noopener noreferrer',
    })
    expect(wrapper.find('script').exists()).toBe(false)
    expect(wrapper.find('img').exists()).toBe(false)
    expect(wrapper.text()).toContain('<script>alert(1)</script>')
    expect(wrapper.text()).toContain('[危险](javascript:alert(1))')
    expect(wrapper.find('pre code').text()).toBe('const x = 1 < 2')
  })

  it('renders tables and nested lists through safe Vue nodes', () => {
    const content = [
      '- 父项',
      '  - 子项',
      '',
      '| 列一 | 列二 |',
      '| --- | ---: |',
      '| A | B |',
    ].join('\n')
    const wrapper = mount(AiMarkdown, { props: { content } })
    expect(wrapper.find('ul ul li').text()).toBe('子项')
    expect(wrapper.find('table').exists()).toBe(true)
    expect(wrapper.findAll('th').map((cell) => cell.text())).toEqual(['列一', '列二'])
    expect(wrapper.findAll('td').map((cell) => cell.text())).toEqual(['A', 'B'])
  })
})
