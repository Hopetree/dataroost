<template>
  <div ref="host" class="json-editor" :style="{ height }" />
</template>

<script setup lang="ts">
import { json } from '@codemirror/lang-json'
import { HighlightStyle, syntaxHighlighting } from '@codemirror/language'
import { EditorState } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import { basicSetup } from 'codemirror'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    modelValue: string
    readonly?: boolean
    height?: string
    ariaLabel?: string
  }>(),
  {
    readonly: false,
    height: '360px',
    ariaLabel: 'JSON 编辑器',
  },
)

const emit = defineEmits<{
  (event: 'update:modelValue', value: string): void
}>()

const host = ref<HTMLDivElement | null>(null)
let view: EditorView | null = null
let applyingExternal = false

const dataroostHighlight = HighlightStyle.define([
  { tag: tags.propertyName, color: 'var(--dr-syn-key)' },
  { tag: tags.string, color: 'var(--dr-syn-string)' },
  { tag: tags.number, color: 'var(--dr-syn-number)' },
  { tag: [tags.bool, tags.null], color: 'var(--dr-syn-bool)' },
  { tag: tags.punctuation, color: 'var(--dr-syn-punct)' },
])

const editorTheme = EditorView.theme({
  '&': {
    backgroundColor: 'var(--dr-code-bg)',
    color: 'var(--dr-code-fg)',
    fontSize: '13px',
    height: '100%',
  },
  '.cm-scroller': {
    fontFamily: 'var(--dr-mono)',
    overflow: 'auto',
  },
  '.cm-content': {
    padding: '10px 0',
    caretColor: '#f8fafc',
  },
  '.cm-gutters': {
    backgroundColor: 'var(--dr-code-bg)',
    color: '#64748b',
    border: 'none',
  },
  '&.cm-focused': {
    outline: 'none',
  },
})

function buildExtensions(): import('@codemirror/state').Extension[] {
  return [
    basicSetup,
    json(),
    syntaxHighlighting(dataroostHighlight),
    editorTheme,
    EditorView.lineWrapping,
    EditorState.readOnly.of(props.readonly),
    EditorView.editable.of(!props.readonly),
    EditorView.contentAttributes.of({
      'aria-label': props.ariaLabel,
      spellcheck: 'false',
    }),
    EditorView.updateListener.of((update) => {
      if (update.docChanged && !applyingExternal) {
        emit('update:modelValue', update.state.doc.toString())
      }
    }),
  ]
}

onMounted(() => {
  if (!host.value) return
  view = new EditorView({
    state: EditorState.create({ doc: props.modelValue, extensions: buildExtensions() }),
    parent: host.value,
  })
})

watch(
  () => props.modelValue,
  (value) => {
    if (!view) return
    const current = view.state.doc.toString()
    if (value === current) return
    applyingExternal = true
    view.dispatch({
      changes: { from: 0, to: current.length, insert: value },
    })
    applyingExternal = false
  },
)

onBeforeUnmount(() => {
  view?.destroy()
  view = null
})

defineExpose({
  focus: () => view?.focus(),
})
</script>

<style scoped>
.json-editor {
  width: 100%;
  min-width: 0;
  flex: 1 1 100%;
  border: 1px solid var(--dr-code-border);
  border-radius: 10px;
  overflow: hidden;
  background: var(--dr-code-bg);
}

.json-editor :deep(.cm-editor) {
  height: 100%;
}
</style>
