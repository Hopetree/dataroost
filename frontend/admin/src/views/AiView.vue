<template>
  <div class="page ai-page">
    <div class="page-heading">
      <div>
        <h1>AI 助手</h1>
        <p>通过对话读取平台数据并执行资源操作；写入类操作会先生成待确认项，确认后才会生效。</p>
      </div>
    </div>
    <AiAssistantPanel mode="page" />
  </div>
</template>

<script setup lang="ts">
import AiAssistantPanel from '@/components/AiAssistantPanel.vue'
</script>

<style scoped>
.ai-page {
  gap: 16px;
}
</style>
