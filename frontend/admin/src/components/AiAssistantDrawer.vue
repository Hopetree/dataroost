<template>
  <el-drawer
    :model-value="modelValue"
    direction="rtl"
    size="min(960px, 96vw)"
    class="ai-chat-drawer"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <template #header>
      <div class="ai-drawer-header">
        <span class="ai-drawer-title">AI 助手</span>
        <span class="muted ai-drawer-sub">在任意页面快速对话</span>
      </div>
    </template>
    <AiAssistantPanel mode="drawer" />
  </el-drawer>
</template>

<script setup lang="ts">
import AiAssistantPanel from './AiAssistantPanel.vue'

withDefaults(defineProps<{ modelValue: boolean }>(), { modelValue: false })
const emit = defineEmits<{ (event: 'update:modelValue', value: boolean): void }>()
</script>

<style>
.el-drawer.ai-chat-drawer .el-drawer__header {
  margin-bottom: 0;
  padding: 13px 18px;
  border-bottom: 1px solid var(--dr-border);
}

.el-drawer.ai-chat-drawer .el-drawer__body {
  padding: 0;
  overflow: hidden;
}

.ai-drawer-header {
  display: flex;
  align-items: baseline;
  gap: 10px;
}

.ai-drawer-title {
  color: var(--dr-text);
  font-size: 16px;
  font-weight: 600;
}

.ai-drawer-sub {
  font-size: 12px;
}
</style>
