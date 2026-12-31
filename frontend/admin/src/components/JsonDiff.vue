<template>
  <div ref="host" class="json-diff" :style="{ height }" />
</template>

<script setup lang="ts">
import { json } from '@codemirror/lang-json'
import { MergeView } from '@codemirror/merge'
import { EditorState, type Extension } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    left: string
    right: string
    height?: string
  }>(),
  { height: '460px' },
)

const host = ref<HTMLDivElement | null>(null)
let mergeView: MergeView | null = null

function readonlyExtensions(): Extension[] {
  return [
    json(),
    EditorState.readOnly.of(true),
    EditorView.editable.of(false),
    EditorView.lineWrapping,
  ]
}

function destroy(): void {
  mergeView?.destroy()
  mergeView = null
}

function render(): void {
  destroy()
  if (!host.value) return
  mergeView = new MergeView({
    a: { doc: props.left, extensions: readonlyExtensions() },
    b: { doc: props.right, extensions: readonlyExtensions() },
    parent: host.value,
    collapseUnchanged: { margin: 3, minSize: 4 },
    highlightChanges: true,
    gutter: true,
  })
}

onMounted(render)
watch(() => [props.left, props.right], render)
onBeforeUnmount(destroy)
</script>

<style scoped>
.json-diff {
  width: 100%;
  min-width: 0;
  border: 1px solid var(--dr-code-border);
  border-radius: 10px;
  overflow: auto;
  background: var(--dr-code-bg);
}

.json-diff :deep(.cm-mergeView) {
  height: 100%;
}

.json-diff :deep(.cm-editor) {
  height: 100%;
}
</style>
