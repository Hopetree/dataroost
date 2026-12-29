<template>
  <div class="ai-panel" :class="props.mode">
    <el-alert
      v-if="!settingsLoading && !aiConfigured"
      type="warning"
      :closable="false"
      show-icon
      title="尚未配置 AI 模型渠道"
    >
      <p class="alert-text">
        请前往左侧「AI 管理」页面配置 OpenAI 兼容接口地址、模型列表与默认模型后开始对话。支持配置一个渠道与多个模型。
      </p>
    </el-alert>
    <el-alert
      v-if="settingsError"
      type="error"
      :closable="false"
      show-icon
      :title="`加载模型配置失败：${errorMessage(settingsError)}`"
    />

    <div class="ai-layout">
      <aside class="panel ai-sidebar">
        <div class="ai-sidebar-head">
          <span class="sidebar-title">历史对话</span>
          <el-button type="primary" size="small" :disabled="sending" @click="startNewConversation">
            <el-icon><Plus /></el-icon>
            <span>新建对话</span>
          </el-button>
        </div>
        <div v-if="conversationsError" class="sidebar-error">
          <p>加载对话失败：{{ errorMessage(conversationsError) }}</p>
          <el-button size="small" @click="() => refetchConversations()">重试</el-button>
        </div>
        <div v-else v-loading="conversationsLoading" class="conversation-list">
          <button
            v-for="conversation in conversations"
            :key="conversation.id"
            type="button"
            class="conversation-item"
            :class="{ active: conversation.id === selectedConversationId }"
            :disabled="sending"
            @click="selectConversation(conversation.id)"
          >
            <span class="conversation-title">{{ conversation.title }}</span>
            <span class="conversation-meta">
              {{ conversation.model }} · {{ formatDateTime(conversation.updated_at) }}
            </span>
            <span class="conversation-delete" role="button" title="删除对话" @click.stop="handleDeleteConversation(conversation)">
              <el-icon><Delete /></el-icon>
            </span>
          </button>
          <div v-if="!conversationsLoading && conversations.length === 0" class="sidebar-empty">
            <p>还没有对话</p>
            <span>在右侧输入问题开始第一次对话</span>
          </div>
        </div>
      </aside>

      <section class="panel ai-chat">
        <header class="ai-chat-head">
          <div class="chat-heading">
            <div class="chat-title">{{ currentConversation?.title ?? '新对话' }}</div>
            <div class="chat-sub muted">
              {{ currentConversation ? `更新于 ${formatDateTime(currentConversation.updated_at)}` : '选择或新建对话，向 AI 描述你的需求' }}
            </div>
          </div>
          <div class="chat-controls">
            <el-select
              v-model="selectedModel"
              :disabled="sending || !aiConfigured"
              placeholder="选择模型"
              style="width: 178px"
            >
              <el-option v-for="model in settings.models" :key="model" :label="model" :value="model" />
            </el-select>
          </div>
        </header>

        <div ref="messagesRef" v-loading="detailLoading" class="ai-messages">
          <div v-if="detailError" class="chat-error-block">
            <p>加载对话失败：{{ errorMessage(detailError) }}</p>
            <el-button size="small" @click="() => refetchDetail()">重试</el-button>
          </div>
          <div v-if="messages.length === 0 && !detailLoading" class="ai-empty">
            <el-icon :size="36"><ChatDotRound /></el-icon>
            <h2>我可以帮你使用和操作 DataRoost 平台</h2>
            <p>
              支持平台知识问答（功能、配置、部署、接入、排障与安全规则），也可查询概览与只读设置，管理集合、记录、版本历史、托管应用元数据、客户端 Token 和备份；执行时会实时展示模型分析与工具调用过程，写入类操作会先生成待确认项，确认后才会执行。
            </p>
            <div class="prompt-chips">
              <button
                v-for="prompt in quickPrompts"
                :key="prompt"
                type="button"
                class="prompt-chip"
                @click="usePrompt(prompt)"
              >
                {{ prompt }}
              </button>
            </div>
            <template v-if="enabledPrompts.length > 0">
              <div class="prompt-divider"><span>常用提示词</span></div>
              <div class="prompt-chips prompt-chips-custom">
                <button
                  v-for="prompt in enabledPrompts"
                  :key="prompt.id"
                  type="button"
                  class="prompt-chip prompt-chip-custom"
                  :title="prompt.content"
                  @click="usePrompt(prompt.content)"
                >
                  {{ prompt.title }}
                </button>
              </div>
            </template>
          </div>

          <template v-for="message in messages" :key="message.id">
            <div class="message-row" :class="message.role">
              <div class="message-meta">
                <span class="message-role">{{ message.role === 'user' ? '你' : 'AI 助手' }}</span>
                <span v-if="message.role === 'assistant' && message.model" class="muted">{{ message.model }}</span>
                <span class="muted">{{ formatDateTime(message.created_at) }}</span>
              </div>
              <AiProcessTrace
                v-if="message.role === 'assistant' && storedSteps(message).length > 0"
                :steps="storedSteps(message)"
                :duration-ms="message.meta?.duration_ms ?? null"
              />
              <AiMarkdown
                v-if="message.role === 'assistant'"
                class="message-bubble markdown"
                :content="message.content"
              />
              <div v-else class="message-bubble plain">{{ message.content }}</div>
              <div v-if="message.role === 'assistant'" class="message-actions">
                <button
                  type="button"
                  class="copy-button"
                  :class="{ copied: copiedMessageId === message.id }"
                  :title="copiedMessageId === message.id ? '已复制' : '复制回复'"
                  :aria-label="copiedMessageId === message.id ? '已复制' : '复制回复'"
                  @click="handleCopyMessage(message)"
                >
                  <el-icon :size="15">
                    <Check v-if="copiedMessageId === message.id" />
                    <CopyDocument v-else />
                  </el-icon>
                </button>
              </div>
            </div>
          </template>

          <template v-if="liveTurn">
            <div class="message-row user live">
              <div class="message-meta">
                <span class="message-role">你</span>
                <span class="muted">{{ formatDateTime(liveTurn.userMessage.created_at) }}</span>
              </div>
              <div class="message-bubble plain">{{ liveTurn.userMessage.content }}</div>
            </div>
            <div class="message-row assistant live">
              <div class="message-meta">
                <span class="message-role">AI 助手</span>
                <span v-if="liveTurn.model" class="muted">{{ liveTurn.model }}</span>
                <span class="muted">处理中</span>
              </div>
              <AiProcessTrace
                :steps="liveTurn.steps"
                :started-at-ms="liveTurn.startedAtMs"
                live
                default-open
              />
              <div class="live-hint">
                AI 正在处理请求，模型分析与工具调用会实时更新；单次模型请求最长 120 秒，请耐心等待。
              </div>
            </div>
          </template>

          <div
            v-for="action in pendingActions"
            :key="action.id"
            class="action-card"
            :class="action.status"
          >
            <div class="action-head">
              <el-tag :type="actionStatusType(action.status)" size="small" effect="light">
                {{ actionStatusLabel(action.status) }}
              </el-tag>
              <strong class="action-summary">{{ action.summary }}</strong>
              <span class="muted mono action-tool">{{ action.tool_name }}</span>
            </div>
            <pre class="action-args">{{ formatArguments(action.arguments) }}</pre>
            <div v-if="action.status === 'pending'" class="action-buttons">
              <el-button
                type="primary"
                size="small"
                :loading="resolvingActionId === action.id"
                @click="handleConfirmAction(action)"
              >
                确认执行
              </el-button>
              <el-button
                size="small"
                :loading="resolvingActionId === action.id"
                @click="handleCancelAction(action)"
              >
                取消
              </el-button>
            </div>
            <div v-else-if="action.status === 'failed'" class="action-message error">
              执行失败：{{ action.error?.message ?? '未知错误' }}
            </div>
            <div v-else-if="action.status === 'executed'" class="action-message success">
              已执行{{ action.resolved_at ? ` · ${formatDateTime(action.resolved_at)}` : '' }}
            </div>
            <div v-else class="action-message muted">
              已取消{{ action.resolved_at ? ` · ${formatDateTime(action.resolved_at)}` : '' }}
            </div>
          </div>
        </div>

        <footer class="ai-composer">
          <el-alert
            v-if="chatError"
            type="error"
            :closable="false"
            show-icon
            :title="chatError"
            class="composer-error"
          />
          <el-input
            v-model="draft"
            type="textarea"
            :autosize="{ minRows: 2, maxRows: 6 }"
            resize="none"
            :disabled="!aiConfigured || sending"
            placeholder="描述你要读取或处理的数据，例如：查看 todo.tasks 集合的记录并总结..."
            @keydown="handleComposerKeydown"
          />
          <div class="composer-foot">
            <span class="muted">Enter 发送 · Shift + Enter 换行</span>
            <el-button
              type="primary"
              :loading="sending"
              :disabled="!aiConfigured || !draft.trim()"
              @click="handleSend"
            >
              <el-icon><Promotion /></el-icon>
              <span>发送</span>
            </el-button>
          </div>
        </footer>
      </section>
    </div>

    <OneTimeTokenDialog
      v-model="tokenDialog.visible"
      :token="tokenDialog.token"
      :client-name="tokenDialog.clientName"
      :title="tokenDialog.title"
      :note="tokenDialog.note"
    />
  </div>
</template>

<script setup lang="ts">
import {
  ChatDotRound,
  Check,
  CopyDocument,
  Delete,
  Plus,
  Promotion,
} from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, nextTick, reactive, ref, watch } from 'vue'
import {
  cancelAiAction,
  confirmAiAction,
  deleteAiConversation,
  getAiConversation,
  getAiSettings,
  listAiConversations,
  listAiPrompts,
  sendAiChatStream,
} from '@/api/ai'
import { errorMessage } from '@/api/http'
import type {
  AiActionStatus,
  AiChatStreamEvent,
  AiConversation,
  AiMessage,
  AiPendingAction,
  AiProcessStep,
  AiSettings,
} from '@/api/types'
import AiMarkdown from '@/components/AiMarkdown.vue'
import AiProcessTrace from '@/components/AiProcessTrace.vue'
import OneTimeTokenDialog from '@/components/OneTimeTokenDialog.vue'
import { copyText } from '@/utils/clipboard'
import { formatDateTime } from '@/utils/format'

const props = withDefaults(defineProps<{ mode?: 'page' | 'drawer' }>(), {
  mode: 'page',
})

const queryClient = useQueryClient()

const quickPrompts = [
  '平台有哪些主要功能？如何接入单页应用？',
  '如何配置局域网访问与 TLS？',
  '概览平台当前数据',
  '查看平台只读设置',
  '列出所有集合及记录数量',
  '创建集合或更新 schema_version',
  '按 ID 前缀检索记录并查看详情',
  '新增、修改或删除记录',
  '查看记录版本历史并恢复指定版本',
  '查看或更新托管应用元数据',
]

const defaultSettings: AiSettings = {
  configured: false,
  base_url: '',
  api_key_configured: false,
  api_key_masked: '',
  models: [],
  default_model: '',
  updated_at: null,
}

const {
  data: settingsData,
  isLoading: settingsLoading,
  error: settingsError,
} = useQuery({
  queryKey: ['aiSettings'],
  queryFn: ({ signal }) => getAiSettings(signal),
})
const settings = computed<AiSettings>(() => settingsData.value?.settings ?? defaultSettings)
const aiConfigured = computed(
  () =>
    settings.value.configured &&
    settings.value.models.length > 0 &&
    Boolean(settings.value.default_model),
)

const {
  data: conversationsData,
  isLoading: conversationsLoading,
  error: conversationsError,
  refetch: refetchConversations,
} = useQuery({
  queryKey: ['aiConversations'],
  queryFn: ({ signal }) => listAiConversations({ page_size: 100 }, signal),
})
const conversations = computed<AiConversation[]>(
  () => conversationsData.value?.conversations ?? [],
)

const { data: promptsData } = useQuery({
  queryKey: ['aiPrompts', 'enabled'],
  queryFn: ({ signal }) => listAiPrompts({ enabled: true }, signal),
})
const enabledPrompts = computed(() => promptsData.value?.prompts ?? [])

const selectedConversationId = ref<string | null>(null)
const selectionInitialized = ref(false)

watch(
  conversations,
  (list) => {
    if (!selectionInitialized.value) {
      selectionInitialized.value = true
      if (list.length > 0) selectedConversationId.value = list[0].id
      return
    }
    if (
      selectedConversationId.value &&
      !list.some((conversation) => conversation.id === selectedConversationId.value)
    ) {
      selectedConversationId.value = null
    }
  },
  { immediate: true },
)

const {
  data: detailData,
  isLoading: detailLoading,
  error: detailError,
  refetch: refetchDetail,
} = useQuery({
  queryKey: computed(() => ['aiConversation', selectedConversationId.value] as const),
  queryFn: ({ signal }) => getAiConversation(selectedConversationId.value ?? '', signal),
  enabled: computed(() => Boolean(selectedConversationId.value)),
})
const messages = computed(() => detailData.value?.messages ?? [])
const pendingActions = computed(() => detailData.value?.pending_actions ?? [])
const currentConversation = computed<AiConversation | null>(
  () =>
    detailData.value?.conversation ??
    conversations.value.find((conversation) => conversation.id === selectedConversationId.value) ??
    null,
)

function storedSteps(message: AiMessage): AiProcessStep[] {
  const steps = message.meta?.tool_steps
  if (!Array.isArray(steps)) return []
  return steps.map((step) => ({ ...step, kind: 'tool' as const }))
}

const selectedModel = ref('')
watch(
  settings,
  (value) => {
    if (!selectedModel.value || !value.models.includes(selectedModel.value)) {
      selectedModel.value = value.default_model || value.models[0] || ''
    }
  },
  { immediate: true },
)

const messagesRef = ref<HTMLElement | null>(null)
async function scrollToBottom(): Promise<void> {
  await nextTick()
  const element = messagesRef.value
  if (element) element.scrollTop = element.scrollHeight
}
watch([messages, pendingActions], () => {
  void scrollToBottom()
})

function usePrompt(prompt: string): void {
  draft.value = prompt
}

function selectConversation(id: string): void {
  if (sending.value) return
  selectedConversationId.value = id
  chatError.value = ''
}

function startNewConversation(): void {
  if (sending.value) return
  selectedConversationId.value = null
  selectionInitialized.value = true
  chatError.value = ''
  draft.value = ''
  void scrollToBottom()
}

interface LiveTurn {
  conversationId: string | null
  model: string
  userMessage: AiMessage
  steps: AiProcessStep[]
  startedAtMs: number
}

const draft = ref('')
const sending = ref(false)
const chatError = ref('')
const copiedMessageId = ref<string | null>(null)
const liveTurn = ref<LiveTurn | null>(null)
watch(
  liveTurn,
  () => {
    void scrollToBottom()
  },
  { deep: true },
)

function applyLiveEvent(event: AiChatStreamEvent): void {
  const live = liveTurn.value
  if (!live) return
  if (event.type === 'started') {
    live.conversationId = event.conversation_id
    live.model = event.model
    live.userMessage = event.user_message
    return
  }
  if (event.type === 'model_start') {
    const id = `model-${event.round}`
    const existing = live.steps.find((step) => step.id === id)
    if (existing) {
      existing.status = 'running'
      existing.duration_ms = null
      existing.started_at_ms = Date.now()
    } else {
      live.steps.push({
        id,
        kind: 'model',
        round: event.round,
        summary: `模型分析（第 ${event.round} 轮）`,
        status: 'running',
        started_at_ms: Date.now(),
      })
    }
    return
  }
  if (event.type === 'model_end') {
    const step = live.steps.find((item) => item.id === `model-${event.round}`)
    if (step) {
      step.status = 'success'
      step.duration_ms = event.duration_ms
    }
    return
  }
  if (event.type === 'tool_start') {
    live.steps.push({
      id: event.id,
      kind: 'tool',
      round: event.round,
      tool_name: event.tool_name,
      summary: event.summary,
      arguments_preview: event.arguments_preview ?? null,
      status: 'running',
      started_at_ms: Date.now(),
    })
    return
  }
  if (event.type === 'tool_end') {
    const index = live.steps.findIndex((item) => item.id === event.id)
    const step: AiProcessStep = {
      id: event.id,
      kind: 'tool',
      round: event.round,
      tool_name: event.tool_name,
      summary: event.summary,
      arguments_preview: event.arguments_preview ?? null,
      status: event.status,
      duration_ms: event.duration_ms,
      result_preview: event.result_preview ?? null,
      error: event.error ?? null,
      started_at_ms: index >= 0 ? live.steps[index].started_at_ms : undefined,
    }
    if (index >= 0) live.steps.splice(index, 1, step)
    else live.steps.push(step)
  }
}

async function handleCopyMessage(message: AiMessage): Promise<void> {
  const ok = await copyText(message.content)
  if (ok) {
    copiedMessageId.value = message.id
    ElMessage.success('已复制回复内容')
    window.setTimeout(() => {
      if (copiedMessageId.value === message.id) copiedMessageId.value = null
    }, 1800)
  } else {
    ElMessage.warning('复制失败，请手动选择文本复制')
  }
}

function handleComposerKeydown(event: KeyboardEvent): void {
  if (event.key !== 'Enter' || event.shiftKey) return
  if (event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  void handleSend()
}

async function handleSend(): Promise<void> {
  const text = draft.value.trim()
  if (!text || sending.value) return
  if (!aiConfigured.value) {
    chatError.value = '尚未配置 AI 模型，请先前往左侧「AI 管理」页面配置模型渠道。'
    return
  }
  sending.value = true
  chatError.value = ''
  const previousDraft = draft.value
  draft.value = ''
  liveTurn.value = {
    conversationId: selectedConversationId.value,
    model: selectedModel.value,
    userMessage: {
      id: `local_${Date.now()}`,
      conversation_id: selectedConversationId.value ?? '',
      role: 'user',
      content: text,
      model: selectedModel.value || null,
      created_at: new Date().toISOString(),
    },
    steps: [],
    startedAtMs: Date.now(),
  }
  try {
    const result = await sendAiChatStream(
      {
        conversation_id: selectedConversationId.value,
        message: text,
        model: selectedModel.value || undefined,
      },
      { onEvent: applyLiveEvent },
    )
    liveTurn.value = null
    selectedConversationId.value = result.conversation.id
    selectionInitialized.value = true
    selectedModel.value = result.model
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['aiConversations'] }),
      queryClient.invalidateQueries({
        queryKey: ['aiConversation', result.conversation.id],
      }),
    ])
    await scrollToBottom()
  } catch (error) {
    const failedConversationId =
      liveTurn.value?.conversationId ?? selectedConversationId.value
    liveTurn.value = null
    chatError.value = errorMessage(error)
    draft.value = previousDraft
    if (failedConversationId) {
      if (selectedConversationId.value !== failedConversationId) {
        selectedConversationId.value = failedConversationId
        selectionInitialized.value = true
      }
      await queryClient.invalidateQueries({
        queryKey: ['aiConversation', failedConversationId],
      })
    }
    await queryClient.invalidateQueries({ queryKey: ['aiConversations'] })
    await scrollToBottom()
  } finally {
    sending.value = false
  }
}

async function handleDeleteConversation(conversation: AiConversation): Promise<void> {
  if (sending.value) return
  try {
    await ElMessageBox.confirm(
      `删除对话「${conversation.title}」？对话消息与待确认操作会一并删除。`,
      '删除对话',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  try {
    await deleteAiConversation(conversation.id)
    if (selectedConversationId.value === conversation.id) {
      selectedConversationId.value = null
    }
    await queryClient.invalidateQueries({ queryKey: ['aiConversations'] })
    ElMessage.success('对话已删除')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  }
}

const resolvingActionId = ref<string | null>(null)

function actionStatusLabel(status: AiActionStatus): string {
  if (status === 'pending') return '待确认'
  if (status === 'executed') return '已执行'
  if (status === 'failed') return '执行失败'
  return '已取消'
}

function actionStatusType(
  status: AiActionStatus,
): 'warning' | 'success' | 'danger' | 'info' {
  if (status === 'pending') return 'warning'
  if (status === 'executed') return 'success'
  if (status === 'failed') return 'danger'
  return 'info'
}

function formatArguments(args: Record<string, unknown>): string {
  try {
    const text = JSON.stringify(args, null, 2)
    return text.length > 4000 ? `${text.slice(0, 4000)}\n…（已截断）` : text
  } catch {
    return String(args)
  }
}

function invalidatePlatformQueries(): Promise<unknown> {
  return Promise.all([
    selectedConversationId.value
      ? queryClient.invalidateQueries({
          queryKey: ['aiConversation', selectedConversationId.value],
        })
      : Promise.resolve(),
    queryClient.invalidateQueries({ queryKey: ['aiConversations'] }),
    queryClient.invalidateQueries({ queryKey: ['overview'] }),
    queryClient.invalidateQueries({ queryKey: ['collections'] }),
    queryClient.invalidateQueries({ queryKey: ['records'] }),
    queryClient.invalidateQueries({ queryKey: ['clients'] }),
    queryClient.invalidateQueries({ queryKey: ['backups'] }),
    queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
    queryClient.invalidateQueries({ queryKey: ['aiPrompts'] }),
  ])
}

const tokenDialog = reactive({
  visible: false,
  token: '',
  clientName: '',
  title: '客户端 Token',
  note: '',
})

async function handleConfirmAction(action: AiPendingAction): Promise<void> {
  try {
    await ElMessageBox.confirm(`确认执行操作：${action.summary}？`, '确认执行', {
      type: 'warning',
      confirmButtonText: '确认执行',
      cancelButtonText: '取消',
    })
  } catch {
    return
  }
  resolvingActionId.value = action.id
  try {
    const response = await confirmAiAction(action.id)
    ElMessage.success('操作已执行')
    if (response.token) {
      const result = response.result as
        | { client?: { name?: string; token_hint?: string } }
        | undefined
      tokenDialog.token = response.token
      tokenDialog.clientName = result?.client?.name ?? 'AI 创建的客户端'
      tokenDialog.title = '客户端 Token'
      tokenDialog.note = 'Token 只显示这一次，请立即复制并保存到对应扩展或应用。'
      tokenDialog.visible = true
    }
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    resolvingActionId.value = null
    await invalidatePlatformQueries()
  }
}

async function handleCancelAction(action: AiPendingAction): Promise<void> {
  try {
    await ElMessageBox.confirm(`取消操作：${action.summary}？`, '取消操作', {
      type: 'warning',
      confirmButtonText: '取消操作',
      cancelButtonText: '不取消',
    })
  } catch {
    return
  }
  resolvingActionId.value = action.id
  try {
    await cancelAiAction(action.id)
    ElMessage.success('操作已取消')
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    resolvingActionId.value = null
    await invalidatePlatformQueries()
  }
}

</script>

<style scoped>
.ai-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-height: 0;
}

.ai-panel.drawer {
  height: 100%;
  gap: 12px;
  padding: 12px 14px;
  overflow: hidden;
}

.alert-text {
  margin: 2px 0 10px;
  line-height: 1.6;
}

.ai-panel > .el-alert {
  flex-shrink: 0;
}

.ai-layout {
  display: grid;
  grid-template-columns: 260px minmax(0, 1fr);
  gap: 16px;
  height: calc(100vh - 230px);
  min-height: 520px;
}

.ai-panel.drawer .ai-layout {
  flex: 1;
  grid-template-columns: 220px minmax(0, 1fr);
  gap: 12px;
  height: auto;
  min-height: 0;
}

.chat-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

.ai-sidebar {
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
  overflow: hidden;
}

.ai-sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 14px 14px 12px;
  border-bottom: 1px solid var(--dr-border);
}

.sidebar-title {
  font-size: 14px;
  font-weight: 600;
}

.sidebar-error {
  padding: 18px 14px;
  color: var(--dr-text-muted);
  font-size: 12.5px;
}

.conversation-list {
  flex: 1;
  min-height: 0;
  min-width: 0;
  overflow-x: hidden;
  overflow-y: auto;
  padding: 8px;
}

.conversation-item {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 4px;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  padding: 10px 30px 10px 11px;
  margin-bottom: 4px;
  overflow: hidden;
  border: 1px solid transparent;
  border-radius: 9px;
  background: transparent;
  color: var(--dr-text);
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  -webkit-appearance: none;
  appearance: none;
}

.conversation-item:hover {
  background: var(--dr-surface-2);
}

.conversation-item:disabled {
  cursor: not-allowed;
  opacity: 0.72;
}

.conversation-item.active {
  border-color: var(--dr-primary);
  background: var(--dr-primary-soft);
}

.conversation-title,
.conversation-meta {
  display: block;
  flex: 0 0 auto;
  width: 100%;
  max-width: 100%;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.conversation-title {
  font-size: 13px;
  font-weight: 550;
}

.conversation-meta {
  color: var(--dr-text-muted);
  font-size: 11.5px;
}

.conversation-delete {
  position: absolute;
  top: 10px;
  right: 8px;
  display: inline-flex;
  padding: 2px;
  border-radius: 6px;
  color: var(--dr-text-muted);
  opacity: 0;
}

.conversation-item:hover .conversation-delete,
.conversation-item.active .conversation-delete {
  opacity: 1;
}

.conversation-delete:hover {
  color: var(--dr-danger);
  background: var(--dr-surface-3);
}

.sidebar-empty {
  padding: 36px 12px;
  color: var(--dr-text-muted);
  font-size: 12.5px;
  text-align: center;
}

.sidebar-empty p {
  margin: 0 0 6px;
  color: var(--dr-text-secondary);
  font-weight: 550;
}

.ai-chat {
  display: flex;
  flex-direction: column;
  min-height: 0;
}

.ai-chat-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 14px 18px;
  border-bottom: 1px solid var(--dr-border);
}

.chat-heading {
  flex: 1 1 auto;
  min-width: 0;
}

.chat-title {
  max-width: 100%;
  overflow: hidden;
  font-size: 14px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chat-sub {
  margin-top: 2px;
  font-size: 12px;
}

.ai-messages {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 18px 20px;
}

.chat-error-block {
  padding: 12px;
  color: var(--dr-text-muted);
  text-align: center;
}

.ai-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  min-height: 260px;
  padding: 30px 16px;
  color: var(--dr-text-muted);
  text-align: center;
}

.ai-empty h2 {
  margin: 12px 0 6px;
  color: var(--dr-text);
  font-size: 16px;
}

.ai-empty p {
  max-width: 520px;
  margin: 0;
  line-height: 1.65;
}

.prompt-chips {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 16px;
}

.prompt-chip {
  padding: 6px 11px;
  border: 1px solid var(--dr-border);
  border-radius: 999px;
  background: var(--dr-surface-2);
  color: var(--dr-text-secondary);
  font-family: inherit;
  font-size: 12.5px;
  cursor: pointer;
}

.prompt-chip:hover {
  border-color: var(--dr-primary);
  color: var(--dr-primary);
}

.prompt-divider {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  margin: 18px 0 2px;
  color: var(--dr-text-muted);
  font-size: 12px;
}

.prompt-divider::before,
.prompt-divider::after {
  content: '';
  flex: 1;
  height: 1px;
  background: var(--dr-border);
}

.prompt-chips-custom {
  margin-top: 4px;
}

.prompt-chip-custom {
  border-color: transparent;
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
  font-weight: 550;
}

.prompt-chip-custom:hover {
  border-color: var(--dr-primary);
  background: var(--dr-primary);
  color: #ffffff;
}

.message-row {
  display: flex;
  flex-direction: column;
  gap: 4px;
  max-width: 88%;
  margin-bottom: 14px;
}

.message-row.user {
  margin-left: auto;
  align-items: flex-end;
}

.message-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  max-width: 100%;
  min-width: 0;
  font-size: 11.5px;
}

.message-role {
  color: var(--dr-text-secondary);
  font-weight: 600;
}

.message-bubble {
  padding: 10px 13px;
  border: 1px solid var(--dr-border);
  border-radius: 12px;
  background: var(--dr-surface-2);
  line-height: 1.65;
  word-break: break-word;
}

.message-bubble.plain {
  white-space: pre-wrap;
}

.message-row.user .message-bubble {
  border-color: var(--dr-primary);
  background: var(--dr-primary-soft);
}

.message-actions {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 1px;
}

.message-row.assistant.live {
  max-width: 100%;
  width: 100%;
}

.live-hint {
  color: var(--dr-text-muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.copy-button {
  display: inline-grid;
  place-items: center;
  width: 26px;
  height: 24px;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--dr-text-muted);
  cursor: pointer;
  transition:
    background-color 0.15s ease,
    color 0.15s ease;
}

.copy-button:hover {
  background: var(--dr-surface-3);
  color: var(--dr-text);
}

.copy-button.copied {
  color: var(--dr-success);
}

.action-card {
  margin: 12px 0;
  padding: 12px 14px;
  border: 1px solid var(--dr-border);
  border-left: 3px solid var(--dr-warning);
  border-radius: 10px;
  background: var(--dr-surface-2);
}

.action-card.executed {
  border-left-color: var(--dr-success);
}

.action-card.failed {
  border-left-color: var(--dr-danger);
}

.action-card.cancelled {
  border-left-color: var(--dr-text-muted);
}

.action-head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.action-summary {
  flex: 1;
  min-width: 160px;
  font-size: 13px;
}

.action-tool {
  font-size: 11.5px;
}

.action-args {
  max-height: 150px;
  margin: 10px 0 0;
  padding: 9px 10px;
  overflow: auto;
  border-radius: 8px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-word;
}

.action-buttons {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.action-message {
  margin-top: 9px;
  font-size: 12.5px;
}

.action-message.error {
  color: var(--dr-danger);
}

.action-message.success {
  color: var(--dr-success);
}

.ai-composer {
  padding: 12px 16px 14px;
  border-top: 1px solid var(--dr-border);
  background: var(--dr-surface);
}

.composer-error {
  margin-bottom: 8px;
}

.composer-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: 8px;
  font-size: 12px;
}

.form-hint {
  margin-top: 5px;
  font-size: 12px;
  line-height: 1.55;
}

.form-hint code {
  padding: 1px 4px;
  border-radius: 4px;
  background: var(--dr-surface-3);
  font-size: 11.5px;
}

@media (max-width: 900px) {
  .ai-layout {
    grid-template-columns: 1fr;
    height: auto;
  }

  .ai-panel.drawer .ai-layout {
    grid-template-columns: 1fr;
    height: auto;
    flex: 1;
    min-height: 0;
  }

  .ai-sidebar {
    max-height: 240px;
  }

  .ai-panel.drawer .ai-sidebar {
    max-height: 170px;
  }

  .ai-chat {
    min-height: 560px;
  }

  .ai-panel.drawer .ai-chat {
    min-height: 0;
  }
}
</style>
