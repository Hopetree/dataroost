<template>
  <el-dialog
    :model-value="modelValue"
    :title="title"
    width="560px"
    :close-on-click-modal="false"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-alert type="warning" :closable="false" show-icon title="Token 只显示这一次">
      <p class="hint">关闭弹窗后将无法再次查看明文 Token。请立即复制并保存到对应扩展或应用的安全位置。</p>
    </el-alert>
    <div class="token-block">
      <div class="token-label">
        <span>{{ clientName }}</span>
        <span v-if="tokenHint" class="muted">{{ tokenHint }}</span>
      </div>
      <div class="token-row">
        <code class="token-value">{{ token }}</code>
        <el-button type="primary" @click="handleCopy">{{ copied ? '已复制' : '复制 Token' }}</el-button>
      </div>
    </div>
    <p v-if="note" class="note muted">{{ note }}</p>
    <template #footer>
      <el-button type="primary" @click="emit('update:modelValue', false)">我已保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { ref } from 'vue'
import { copyText } from '@/utils/clipboard'

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    token: string
    clientName?: string
    tokenHint?: string
    title?: string
    note?: string
  }>(),
  { clientName: '', tokenHint: '', title: '客户端 Token', note: '' },
)
const emit = defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()

const copied = ref(false)

async function handleCopy(): Promise<void> {
  const ok = await copyText(props.token)
  if (ok) {
    copied.value = true
    ElMessage.success('Token 已复制到剪贴板')
    window.setTimeout(() => (copied.value = false), 1800)
  } else {
    ElMessage.warning('复制失败，请手动选择文本复制')
  }
}
</script>

<style scoped>
.hint {
  margin: 2px 0 0;
  line-height: 1.6;
}

.token-block {
  margin-top: 16px;
  padding: 14px;
  border: 1px solid var(--dr-border);
  border-radius: 10px;
  background: var(--dr-surface-2);
}

.token-label {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 8px;
  font-size: 12.5px;
  font-weight: 600;
}

.token-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.token-value {
  flex: 1;
  min-width: 220px;
  padding: 9px 11px;
  border-radius: 8px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-size: 12.5px;
  word-break: break-all;
  user-select: all;
}

.note {
  margin: 12px 0 0;
  font-size: 12.5px;
}
</style>
