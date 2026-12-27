<template>
  <div class="process-trace" :class="{ live: props.live }">
    <button
      type="button"
      class="trace-header"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <el-icon class="trace-chevron" :size="13">
        <ArrowDown v-if="expanded" />
        <ArrowRight v-else />
      </el-icon>
      <span class="trace-title">{{ headerTitle }}</span>
      <span class="trace-summary">{{ headerSummary }}</span>
      <span v-if="running" class="trace-live-state">
        <span class="spinner" aria-hidden="true"></span>
        <span>进行中 {{ formatDuration(elapsedMs) }}</span>
      </span>
      <el-tag v-else-if="failedCount > 0" type="danger" size="small" effect="light">
        有失败
      </el-tag>
      <el-tag v-else-if="pendingCount > 0" type="warning" size="small" effect="light">
        {{ pendingCount }} 个待确认
      </el-tag>
      <el-tag v-else type="success" size="small" effect="light">已完成</el-tag>
    </button>

    <template v-if="expanded">
      <ol v-if="props.steps.length > 0" class="trace-steps">
        <li
          v-for="step in props.steps"
          :key="step.id"
          class="trace-step"
          :class="[step.kind, step.status]"
        >
          <span class="step-marker" aria-hidden="true">
            <span v-if="step.status === 'running'" class="spinner"></span>
            <el-icon v-else-if="step.status === 'success'" :size="14">
              <CircleCheck />
            </el-icon>
            <el-icon v-else-if="step.status === 'error'" :size="14">
              <CircleClose />
            </el-icon>
            <el-icon v-else :size="14">
              <WarningFilled />
            </el-icon>
          </span>
          <div class="step-body">
            <div class="step-line">
              <span class="step-title">{{ step.summary }}</span>
              <span v-if="step.kind === 'tool' && step.tool_name" class="step-tool">
                {{ step.tool_name }}
              </span>
              <span class="step-status">{{ statusLabel(step) }}</span>
              <span v-if="stepDuration(step)" class="step-duration">{{ stepDuration(step) }}</span>
            </div>
            <div v-if="step.status === 'error' && step.error?.message" class="step-error-message">
              {{ step.error.code ? `[${step.error.code}] ` : '' }}{{ step.error.message }}
            </div>
            <details v-if="hasDetails(step)" class="step-details">
              <summary>查看参数与结果</summary>
              <div v-if="step.arguments_preview" class="step-detail-block">
                <span class="step-detail-label">参数</span>
                <pre>{{ step.arguments_preview }}</pre>
              </div>
              <div v-if="step.error" class="step-detail-block error">
                <span class="step-detail-label">错误</span>
                <pre>{{ formatError(step.error) }}</pre>
              </div>
              <div v-if="step.result_preview" class="step-detail-block">
                <span class="step-detail-label">结果</span>
                <pre>{{ step.result_preview }}</pre>
              </div>
            </details>
          </div>
        </li>
      </ol>
      <div v-else class="trace-empty">等待模型响应…</div>
    </template>
  </div>
</template>

<script setup lang="ts">
import {
  ArrowDown,
  ArrowRight,
  CircleCheck,
  CircleClose,
  WarningFilled,
} from '@element-plus/icons-vue'
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import type { AiErrorPayload, AiProcessStep } from '@/api/types'

const props = withDefaults(
  defineProps<{
    steps: AiProcessStep[]
    live?: boolean
    defaultOpen?: boolean
    durationMs?: number | null
    startedAtMs?: number | null
  }>(),
  {
    live: false,
    defaultOpen: false,
    durationMs: null,
    startedAtMs: null,
  },
)

const expanded = ref(props.defaultOpen || props.live)

const now = ref(Date.now())
let timer: number | null = null

const running = computed(() => props.steps.some((step) => step.status === 'running'))

function stopTimer(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

function startTimer(): void {
  if (timer === null) {
    timer = window.setInterval(() => {
      now.value = Date.now()
    }, 250)
  }
}

watch(
  running,
  (isRunning) => {
    if (isRunning) startTimer()
    else stopTimer()
  },
  { immediate: true },
)

onBeforeUnmount(stopTimer)

const toolSteps = computed(() => props.steps.filter((step) => step.kind === 'tool'))
const failedCount = computed(
  () => props.steps.filter((step) => step.status === 'error').length,
)
const pendingCount = computed(
  () => props.steps.filter((step) => step.status === 'pending_confirmation').length,
)

const elapsedMs = computed(() => {
  if (typeof props.durationMs === 'number' && props.durationMs >= 0) {
    return props.durationMs
  }
  if (running.value) {
    const started = props.steps.reduce<number | null>((earliest, step) => {
      if (typeof step.started_at_ms !== 'number') return earliest
      return earliest === null ? step.started_at_ms : Math.min(earliest, step.started_at_ms)
    }, props.startedAtMs ?? null)
    if (started !== null) return Math.max(now.value - started, 0)
  }
  return props.steps.reduce(
    (total, step) => total + (typeof step.duration_ms === 'number' ? step.duration_ms : 0),
    0,
  )
})

const headerTitle = computed(() => (running.value ? 'AI 执行过程' : '执行过程'))

const headerSummary = computed(() => {
  if (props.steps.length === 0) return '等待模型响应'
  const parts: string[] = []
  if (toolSteps.value.length > 0) parts.push(`${toolSteps.value.length} 个工具调用`)
  const modelRounds = props.steps.filter((step) => step.kind === 'model').length
  if (modelRounds > 0) parts.push(`${modelRounds} 轮模型分析`)
  if (failedCount.value > 0) parts.push(`${failedCount.value} 个失败`)
  if (pendingCount.value > 0) parts.push(`${pendingCount.value} 个待确认`)
  if (!running.value) {
    const duration = formatDuration(elapsedMs.value)
    if (duration) parts.push(`耗时 ${duration}`)
  }
  return parts.join(' · ')
})

function formatDuration(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return ''
  const safe = Math.max(0, Math.round(ms))
  if (safe < 1000) return `${safe} ms`
  const seconds = safe / 1000
  if (seconds < 60) return `${Number(seconds.toFixed(1))} 秒`
  const minutes = Math.floor(seconds / 60)
  const rest = Math.round(seconds % 60)
  return `${minutes} 分 ${rest} 秒`
}

function statusLabel(step: AiProcessStep): string {
  if (step.status === 'running') return step.kind === 'model' ? '分析中' : '执行中'
  if (step.status === 'success') return step.kind === 'model' ? '完成' : '成功'
  if (step.status === 'error') return '失败'
  return '待确认'
}

function stepDuration(step: AiProcessStep): string {
  if (step.status === 'running' && typeof step.started_at_ms === 'number') {
    return formatDuration(Math.max(now.value - step.started_at_ms, 0))
  }
  if (typeof step.duration_ms === 'number') return formatDuration(step.duration_ms)
  return ''
}

function hasDetails(step: AiProcessStep): boolean {
  return Boolean(step.arguments_preview || step.result_preview || step.error)
}

function formatError(error: AiErrorPayload): string {
  const lines: string[] = []
  if (error.code) lines.push(`[${error.code}] ${error.message ?? ''}`.trimEnd())
  else if (error.message) lines.push(error.message)
  if (error.details && Object.keys(error.details).length > 0) {
    lines.push(JSON.stringify(error.details, null, 2))
  }
  return lines.join('\n') || '工具执行失败'
}
</script>

<style scoped>
.process-trace {
  width: 100%;
  margin: 2px 0 6px;
  overflow: hidden;
  border: 1px solid var(--dr-border);
  border-radius: 10px;
  background: var(--dr-surface-2);
}

.trace-header {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  padding: 8px 10px;
  border: 0;
  background: transparent;
  color: var(--dr-text-secondary);
  font-family: inherit;
  font-size: 12.5px;
  text-align: left;
  cursor: pointer;
}

.trace-header:hover {
  background: var(--dr-surface-3);
}

.trace-chevron {
  flex-shrink: 0;
  color: var(--dr-text-muted);
}

.trace-title {
  flex-shrink: 0;
  color: var(--dr-text);
  font-weight: 600;
}

.trace-summary {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  color: var(--dr-text-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.trace-live-state {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  flex-shrink: 0;
  color: var(--dr-primary);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}

.trace-steps {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 0;
  padding: 5px 10px 9px;
  border-top: 1px solid var(--dr-border);
  list-style: none;
}

.trace-step {
  display: flex;
  gap: 8px;
  padding: 5px 0;
}

.step-marker {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  width: 18px;
  height: 20px;
  color: var(--dr-text-muted);
}

.trace-step.success .step-marker {
  color: var(--dr-success);
}

.trace-step.error .step-marker {
  color: var(--dr-danger);
}

.trace-step.pending_confirmation .step-marker {
  color: var(--dr-warning);
}

.trace-step.running .step-marker {
  color: var(--dr-primary);
}

.step-body {
  flex: 1;
  min-width: 0;
}

.step-line {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 12.5px;
  line-height: 1.5;
}

.step-title {
  color: var(--dr-text);
  font-weight: 550;
  word-break: break-word;
}

.step-tool {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--dr-surface-3);
  color: var(--dr-text-muted);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
}

.step-status {
  color: var(--dr-text-muted);
  font-size: 11px;
}

.step-duration {
  color: var(--dr-text-muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.step-error-message {
  margin-top: 3px;
  color: var(--dr-danger);
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

.step-details {
  margin-top: 4px;
}

.step-details summary {
  width: fit-content;
  color: var(--dr-text-muted);
  font-size: 11.5px;
  cursor: pointer;
  user-select: none;
}

.step-details summary:hover {
  color: var(--dr-primary);
}

.step-detail-block {
  margin-top: 5px;
}

.step-detail-label {
  display: block;
  margin-bottom: 2px;
  color: var(--dr-text-muted);
  font-size: 10.5px;
}

.step-detail-block pre {
  max-height: 160px;
  margin: 0;
  padding: 7px 8px;
  overflow: auto;
  border-radius: 7px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.step-detail-block.error pre {
  box-shadow: inset 2px 0 0 var(--dr-danger);
}

.trace-empty {
  padding: 0 10px 10px;
  color: var(--dr-text-muted);
  font-size: 12px;
}

.spinner {
  display: inline-block;
  width: 12px;
  height: 12px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: dr-trace-spin 0.8s linear infinite;
}

@keyframes dr-trace-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>
