<script lang="ts">
import { defineComponent, h, type VNode } from 'vue'
import {
  parseMarkdown,
  type MarkdownBlock,
  type MarkdownInline,
  type TableAlign,
} from '@/utils/markdown'

function renderInline(tokens: MarkdownInline[]): Array<VNode | string> {
  return tokens.map((token): VNode | string => {
    switch (token.type) {
      case 'text':
        return token.text
      case 'br':
        return h('br')
      case 'code':
        return h('code', { class: 'md-inline-code' }, token.text)
      case 'strong':
        return h('strong', renderInline(token.children))
      case 'em':
        return h('em', renderInline(token.children))
      case 'del':
        return h('del', renderInline(token.children))
      case 'link':
        return h(
          'a',
          {
            class: 'md-link',
            href: token.href,
            target: '_blank',
            rel: 'noopener noreferrer',
          },
          renderInline(token.children),
        )
      default:
        return ''
    }
  })
}

function alignStyle(align: TableAlign): { textAlign: 'left' | 'center' | 'right' } | undefined {
  if (!align) return undefined
  return { textAlign: align }
}

function renderBlock(block: MarkdownBlock): VNode {
  switch (block.type) {
    case 'paragraph':
      return h('p', { class: 'md-p' }, renderInline(block.inline))
    case 'heading':
      return h(
        `h${block.level}`,
        { class: ['md-heading', `md-h${block.level}`] },
        renderInline(block.inline),
      )
    case 'code':
      return h('div', { class: 'md-code-block' }, [
        block.lang ? h('div', { class: 'md-code-lang' }, block.lang) : null,
        h('pre', { class: 'md-code-pre' }, [h('code', block.text)]),
      ])
    case 'blockquote':
      return h('blockquote', { class: 'md-quote' }, renderBlocks(block.blocks))
    case 'list':
      return h(
        block.ordered ? 'ol' : 'ul',
        {
          class: ['md-list', block.ordered ? 'md-list-ordered' : 'md-list-unordered'],
          start: block.ordered ? block.start : undefined,
        },
        block.items.map((item) =>
          h('li', { class: 'md-li' }, [
            ...renderInline(item.inline),
            ...renderBlocks(item.children),
          ]),
        ),
      )
    case 'table':
      return h('div', { class: 'md-table-wrap' }, [
        h('table', { class: 'md-table' }, [
          h('thead', [
            h(
              'tr',
              block.headers.map((cell, cellIndex) =>
                h(
                  'th',
                  {
                    class: 'md-th',
                    style: alignStyle(block.align[cellIndex] ?? null),
                  },
                  renderInline(cell),
                ),
              ),
            ),
          ]),
          h(
            'tbody',
            block.rows.map((row) =>
              h(
                'tr',
                row.map((cell, cellIndex) =>
                  h(
                    'td',
                    {
                      class: 'md-td',
                      style: alignStyle(block.align[cellIndex] ?? null),
                    },
                    renderInline(cell),
                  ),
                ),
              ),
            ),
          ),
        ]),
      ])
    case 'hr':
      return h('hr', { class: 'md-hr' })
    default:
      return h('p', { class: 'md-p' })
  }
}

function renderBlocks(blocks: MarkdownBlock[]): VNode[] {
  return blocks.map(renderBlock)
}

export default defineComponent({
  name: 'AiMarkdown',
  props: {
    content: { type: String, required: true },
  },
  setup(props) {
    return () => h('div', { class: 'ai-markdown' }, renderBlocks(parseMarkdown(props.content)))
  },
})
</script>

<style>
.ai-markdown {
  line-height: 1.65;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.ai-markdown > :first-child {
  margin-top: 0;
}

.ai-markdown > :last-child {
  margin-bottom: 0;
}

.ai-markdown .md-p {
  margin: 0 0 0.7em;
}

.ai-markdown .md-heading {
  margin: 0.9em 0 0.45em;
  color: var(--dr-text);
  font-weight: 650;
  line-height: 1.4;
}

.ai-markdown .md-h1 {
  font-size: 1.3em;
}

.ai-markdown .md-h2 {
  font-size: 1.18em;
}

.ai-markdown .md-h3 {
  font-size: 1.08em;
}

.ai-markdown .md-h4,
.ai-markdown .md-h5,
.ai-markdown .md-h6 {
  font-size: 1em;
}

.ai-markdown .md-inline-code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-family: var(--dr-mono);
  font-size: 0.9em;
  word-break: break-word;
}

.ai-markdown .md-code-block {
  margin: 0.6em 0 0.8em;
  overflow: hidden;
  border: 1px solid var(--dr-code-border);
  border-radius: 9px;
  background: var(--dr-code-bg);
}

.ai-markdown .md-code-lang {
  padding: 5px 10px;
  border-bottom: 1px solid var(--dr-code-border);
  color: #94a3b8;
  font-family: var(--dr-mono);
  font-size: 11px;
  letter-spacing: 0.03em;
}

.ai-markdown .md-code-pre {
  margin: 0;
  padding: 10px 12px;
  overflow-x: auto;
  color: var(--dr-code-fg);
  font-family: var(--dr-mono);
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre;
}

.ai-markdown .md-code-pre code {
  font-family: inherit;
}

.ai-markdown .md-quote {
  margin: 0.6em 0;
  padding: 2px 0 2px 12px;
  border-left: 3px solid var(--dr-border-strong);
  color: var(--dr-text-secondary);
}

.ai-markdown .md-list {
  margin: 0.35em 0 0.7em;
  padding-left: 1.45em;
}

.ai-markdown .md-li {
  margin: 0.18em 0;
}

.ai-markdown .md-li > .md-list {
  margin-top: 0.15em;
  margin-bottom: 0.15em;
}

.ai-markdown .md-link {
  color: var(--dr-primary);
  text-decoration: underline;
  text-underline-offset: 2px;
}

.ai-markdown .md-hr {
  margin: 0.85em 0;
  border: none;
  border-top: 1px solid var(--dr-border);
}

.ai-markdown .md-table-wrap {
  margin: 0.6em 0 0.75em;
  overflow-x: auto;
}

.ai-markdown .md-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.94em;
}

.ai-markdown .md-th,
.ai-markdown .md-td {
  padding: 6px 10px;
  border: 1px solid var(--dr-border);
  text-align: left;
  vertical-align: top;
}

.ai-markdown .md-th {
  background: var(--dr-surface-2);
  color: var(--dr-text-secondary);
  font-weight: 600;
}
</style>
