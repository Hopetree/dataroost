<template>
  <div class="page ai-manage-page">
    <div class="page-heading">
      <div>
        <h1>AI 管理</h1>
        <p>配置 OpenAI 兼容模型渠道，管理 AI 助手历史会话（支持过滤、快捷日期筛选与批量删除）。</p>
      </div>
      <div class="page-actions">
        <el-button :loading="settingsLoading" @click="() => refetchSettings()">
          <el-icon><Refresh /></el-icon>
          <span>刷新配置</span>
        </el-button>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="ai-manage-tabs">
      <el-tab-pane label="模型配置" name="config">
        <el-alert
          v-if="settingsError"
          type="error"
          :closable="false"
          show-icon
          :title="`加载模型配置失败：${errorMessage(settingsError)}`"
          class="tab-alert"
        />
        <div class="panel">
          <div class="panel-header">
            <h2>模型渠道与模型列表</h2>
            <div class="config-status">
              <el-tag :type="settings.configured ? 'success' : 'warning'" size="small" effect="light">
                {{ settings.configured ? '已配置' : '未配置' }}
              </el-tag>
              <span v-if="settings.updated_at" class="muted">
                最近更新：{{ formatDateTime(settings.updated_at) }}
              </span>
            </div>
          </div>
          <div v-loading="settingsLoading" class="panel-body">
            <el-form label-position="top" class="config-form">
              <el-form-item label="API Base URL">
                <el-input
                  v-model="configForm.base_url"
                  placeholder="例如 http://127.0.0.1:8000/v1"
                  clearable
                />
                <div class="form-hint muted">
                  OpenAI 兼容接口地址，系统请求 <code>{base_url}/chat/completions</code>；HTTPS 不校验服务端证书。
                </div>
              </el-form-item>
              <el-form-item label="API Key（可选）">
                <el-input
                  v-model="configForm.api_key"
                  type="password"
                  show-password
                  autocomplete="new-password"
                  :placeholder="
                    settings.api_key_configured
                      ? `已配置（${settings.api_key_masked}），留空保持不变`
                      : '可留空'
                  "
                />
                <el-checkbox
                  v-if="settings.api_key_configured"
                  v-model="configForm.clear_api_key"
                >
                  清除已保存的 API Key
                </el-checkbox>
              </el-form-item>
              <el-form-item label="模型列表">
                <el-select
                  v-model="configForm.models"
                  multiple
                  filterable
                  allow-create
                  default-first-option
                  :reserve-keyword="false"
                  placeholder="输入模型名后回车添加，可添加多个"
                  style="width: 100%"
                >
                  <el-option
                    v-for="model in configForm.models"
                    :key="model"
                    :label="model"
                    :value="model"
                  />
                </el-select>
                <div class="form-hint muted">支持配置多个模型；每个模型名不能为空。</div>
              </el-form-item>
              <el-form-item label="默认模型">
                <el-select
                  v-model="configForm.default_model"
                  :disabled="configForm.models.length === 0"
                  placeholder="选择默认对话模型"
                  style="width: 100%"
                >
                  <el-option
                    v-for="model in configForm.models"
                    :key="model"
                    :label="model"
                    :value="model"
                  />
                </el-select>
                <div class="form-hint muted">未指定模型时使用默认模型进行对话。</div>
              </el-form-item>
              <div class="config-actions">
                <el-button type="primary" :loading="savingConfig" @click="handleSaveConfig">
                  保存配置
                </el-button>
                <el-button :disabled="savingConfig" @click="syncConfigForm">重置表单</el-button>
              </div>
            </el-form>
          </div>
        </div>
      </el-tab-pane>

      <el-tab-pane label="会话管理" name="conversations">
        <div class="panel">
          <div class="panel-body conversation-filters">
            <div class="filter-row">
              <el-input
                v-model="keywordInput"
                placeholder="按对话标题搜索"
                clearable
                class="filter-keyword"
                @keyup.enter="applyKeyword"
                @clear="applyKeyword"
              >
                <template #prefix>
                  <el-icon><Search /></el-icon>
                </template>
              </el-input>
              <el-select
                v-model="modelFilter"
                clearable
                filterable
                placeholder="全部模型"
                class="filter-model"
              >
                <el-option v-for="model in modelOptions" :key="model" :label="model" :value="model" />
              </el-select>
              <el-select v-model="dateField" class="filter-date-field">
                <el-option label="按更新时间" value="updated" />
                <el-option label="按创建时间" value="created" />
              </el-select>
              <el-date-picker
                v-model="dateRange"
                type="daterange"
                range-separator="至"
                start-placeholder="开始日期"
                end-placeholder="结束日期"
                :shortcuts="dateShortcuts"
                :clearable="true"
                unlink-panels
                class="filter-date-range"
              />
              <el-checkbox v-model="onlyPending">仅看有待确认操作</el-checkbox>
              <el-button type="primary" @click="applyKeyword">
                <el-icon><Search /></el-icon>
                <span>查询</span>
              </el-button>
              <el-button @click="resetFilters">重置</el-button>
            </div>
          </div>

          <div class="conversation-actions">
            <div class="selection-info">
              <span v-if="selectedIds.length > 0" class="selected-count">
                已选择 {{ selectedIds.length }} 个会话
              </span>
              <span v-else class="muted">共 {{ formatNumber(total) }} 个会话</span>
            </div>
            <div class="action-buttons">
              <el-button :loading="conversationsFetching" @click="() => refetchConversations()">
                <el-icon><Refresh /></el-icon>
                <span>刷新</span>
              </el-button>
              <el-button
                type="danger"
                :disabled="selectedIds.length === 0"
                :loading="batchDeleting"
                @click="handleBatchDelete"
              >
                <el-icon><Delete /></el-icon>
                <span>批量删除</span>
              </el-button>
            </div>
          </div>

          <div v-if="conversationsError" class="empty-block">
            <p>加载会话失败：{{ errorMessage(conversationsError) }}</p>
            <el-button type="primary" size="small" @click="() => refetchConversations()">
              重试
            </el-button>
          </div>
          <el-table
            v-else
            ref="tableRef"
            v-loading="conversationsLoading"
            :data="conversations"
            row-key="id"
            class="conversation-table"
            style="width: 100%"
            @selection-change="handleSelectionChange"
          >
            <el-table-column type="selection" width="46" />
            <el-table-column label="对话标题" min-width="260">
              <template #default="{ row }">
                <div class="conversation-title-cell">{{ row.title }}</div>
                <div class="mono muted conversation-id-cell">{{ row.id }}</div>
              </template>
            </el-table-column>
            <el-table-column label="模型" min-width="150">
              <template #default="{ row }">
                <el-tag size="small" effect="plain" class="model-tag">{{ row.model }}</el-tag>
              </template>
            </el-table-column>
            <el-table-column label="消息数" width="90">
              <template #default="{ row }">
                <span class="cell-nowrap">{{ formatNumber(row.message_count ?? 0) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="待确认操作" width="120">
              <template #default="{ row }">
                <el-tag
                  v-if="(row.pending_count ?? 0) > 0"
                  type="warning"
                  size="small"
                  effect="light"
                >
                  {{ row.pending_count }} 个待确认
                </el-tag>
                <span v-else class="muted">—</span>
              </template>
            </el-table-column>
            <el-table-column label="创建时间" width="170">
              <template #default="{ row }">
                <span class="cell-nowrap">{{ formatDateTime(row.created_at) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="最近更新" width="170">
              <template #default="{ row }">
                <span class="cell-nowrap">{{ formatDateTime(row.updated_at) }}</span>
              </template>
            </el-table-column>
            <el-table-column label="操作" width="100" fixed="right">
              <template #default="{ row }">
                <el-button
                  type="danger"
                  text
                  size="small"
                  :loading="deletingId === row.id"
                  @click="handleDeleteConversation(row)"
                >
                  删除
                </el-button>
              </template>
            </el-table-column>
            <template #empty>
              <div class="empty-block">
                <p>没有符合条件的会话。调整筛选条件或重置后再试。</p>
              </div>
            </template>
          </el-table>

          <div v-if="total > 0" class="pagination-bar">
            <el-pagination
              v-model:current-page="page"
              v-model:page-size="pageSize"
              :page-sizes="[20, 50, 100]"
              :total="total"
              layout="total, sizes, prev, pager, next, jumper"
              background
            />
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup lang="ts">
import { Delete, Refresh, Search } from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, reactive, ref, watch } from 'vue'
import {
  batchDeleteAiConversations,
  deleteAiConversation,
  getAiSettings,
  listAiConversations,
  updateAiSettings,
} from '@/api/ai'
import { errorMessage } from '@/api/http'
import type {
  AiConversation,
  AiConversationListParams,
  AiSettings,
} from '@/api/types'
import { formatDateTime, formatNumber } from '@/utils/format'

interface DateShortcut {
  text: string
  value: () => [Date, Date]
}

const queryClient = useQueryClient()
const activeTab = ref<'config' | 'conversations'>('config')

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
  refetch: refetchSettings,
} = useQuery({
  queryKey: ['aiSettings'],
  queryFn: ({ signal }) => getAiSettings(signal),
})
const settings = computed<AiSettings>(() => settingsData.value?.settings ?? defaultSettings)

const configForm = reactive({
  base_url: '',
  api_key: '',
  models: [] as string[],
  default_model: '',
  clear_api_key: false,
})
const savingConfig = ref(false)

function syncConfigForm(): void {
  const value = settings.value
  configForm.base_url = value.base_url
  configForm.api_key = ''
  configForm.models = [...value.models]
  configForm.default_model = value.default_model
  configForm.clear_api_key = false
}

watch(settings, () => syncConfigForm(), { immediate: true })

watch(
  () => configForm.models,
  (models) => {
    if (configForm.default_model && !models.includes(configForm.default_model)) {
      configForm.default_model = models[0] ?? ''
    }
  },
  { deep: true },
)

async function handleSaveConfig(): Promise<void> {
  const baseUrl = configForm.base_url.trim()
  const models = Array.from(
    new Set(
      configForm.models
        .map((model) => model.trim())
        .filter((model) => model.length > 0),
    ),
  )
  if (!baseUrl) {
    ElMessage.warning('请填写 API Base URL')
    return
  }
  if (models.length === 0) {
    ElMessage.warning('请至少配置一个模型')
    return
  }
  if (!configForm.default_model || !models.includes(configForm.default_model)) {
    ElMessage.warning('请选择默认模型')
    return
  }
  savingConfig.value = true
  try {
    const payload: {
      base_url: string
      models: string[]
      default_model: string
      api_key?: string
    } = {
      base_url: baseUrl,
      models,
      default_model: configForm.default_model,
    }
    if (configForm.clear_api_key) {
      payload.api_key = ''
    } else if (configForm.api_key.trim()) {
      payload.api_key = configForm.api_key.trim()
    }
    await updateAiSettings(payload)
    ElMessage.success('模型配置已保存')
    await queryClient.invalidateQueries({ queryKey: ['aiSettings'] })
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    savingConfig.value = false
  }
}

// --- conversation management ------------------------------------------------

function startOfDay(date: Date): Date {
  const value = new Date(date)
  value.setHours(0, 0, 0, 0)
  return value
}

function endOfDay(date: Date): Date {
  const value = new Date(date)
  value.setHours(23, 59, 59, 999)
  return value
}

function addDays(date: Date, days: number): Date {
  const value = new Date(date)
  value.setDate(value.getDate() + days)
  return value
}

const dateShortcuts: DateShortcut[] = [
  {
    text: '今天',
    value: () => [startOfDay(new Date()), endOfDay(new Date())],
  },
  {
    text: '昨天',
    value: () => {
      const day = addDays(new Date(), -1)
      return [startOfDay(day), endOfDay(day)]
    },
  },
  {
    text: '最近 7 天',
    value: () => {
      const today = new Date()
      return [startOfDay(addDays(today, -6)), endOfDay(today)]
    },
  },
  {
    text: '最近 30 天',
    value: () => {
      const today = new Date()
      return [startOfDay(addDays(today, -29)), endOfDay(today)]
    },
  },
  {
    text: '本月',
    value: () => {
      const today = new Date()
      const firstDay = new Date(today.getFullYear(), today.getMonth(), 1)
      return [startOfDay(firstDay), endOfDay(today)]
    },
  },
  {
    text: '上月',
    value: () => {
      const today = new Date()
      const firstDay = new Date(today.getFullYear(), today.getMonth() - 1, 1)
      const lastDay = new Date(today.getFullYear(), today.getMonth(), 0)
      return [startOfDay(firstDay), endOfDay(lastDay)]
    },
  },
]

const page = ref(1)
const pageSize = ref(20)
const keywordInput = ref('')
const keyword = ref('')
const modelFilter = ref('')
const dateField = ref<'created' | 'updated'>('updated')
const dateRange = ref<[Date, Date] | null>(null)
const onlyPending = ref(false)
const selectedIds = ref<string[]>([])
const tableRef = ref<{ clearSelection: () => void } | null>(null)
const batchDeleting = ref(false)
const deletingId = ref<string | null>(null)

const queryParams = computed<AiConversationListParams>(() => ({
  page: page.value,
  page_size: pageSize.value,
  q: keyword.value || undefined,
  model: modelFilter.value || undefined,
  date_field: dateField.value,
  date_from: dateRange.value ? startOfDay(dateRange.value[0]).toISOString() : undefined,
  date_to: dateRange.value ? endOfDay(dateRange.value[1]).toISOString() : undefined,
  pending: onlyPending.value ? true : undefined,
}))

const {
  data: conversationsData,
  isLoading: conversationsLoading,
  isFetching: conversationsFetching,
  error: conversationsError,
  refetch: refetchConversations,
} = useQuery({
  queryKey: computed(() => ['aiManageConversations', queryParams.value] as const),
  queryFn: ({ signal }) => listAiConversations(queryParams.value, signal),
})

const conversations = computed<AiConversation[]>(
  () => conversationsData.value?.conversations ?? [],
)
const total = computed(() => conversationsData.value?.total ?? 0)
const modelOptions = computed(() => {
  const values = new Set<string>([
    ...settings.value.models,
    ...(conversationsData.value?.models ?? []),
  ])
  return Array.from(values).sort()
})

watch([modelFilter, dateField, dateRange, onlyPending], () => {
  page.value = 1
})
watch(pageSize, () => {
  page.value = 1
})
watch([keyword, modelFilter, dateField, dateRange, onlyPending, page, pageSize], () => {
  tableRef.value?.clearSelection()
  selectedIds.value = []
})
watch(total, (value) => {
  const maxPage = Math.max(1, Math.ceil(value / pageSize.value))
  if (page.value > maxPage) page.value = maxPage
})

function applyKeyword(): void {
  keyword.value = keywordInput.value.trim()
  page.value = 1
}

function resetFilters(): void {
  keywordInput.value = ''
  keyword.value = ''
  modelFilter.value = ''
  dateField.value = 'updated'
  dateRange.value = null
  onlyPending.value = false
  page.value = 1
  pageSize.value = 20
}

function handleSelectionChange(rows: AiConversation[]): void {
  selectedIds.value = rows.map((row) => row.id)
}

async function invalidateConversationQueries(): Promise<void> {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ['aiManageConversations'] }),
    queryClient.invalidateQueries({ queryKey: ['aiConversations'] }),
  ])
}

async function handleBatchDelete(): Promise<void> {
  if (selectedIds.value.length === 0) return
  const count = selectedIds.value.length
  try {
    await ElMessageBox.confirm(
      `确认删除选中的 ${count} 个会话？对话消息与待确认操作会一并删除且无法恢复。`,
      '批量删除会话',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  batchDeleting.value = true
  try {
    const result = await batchDeleteAiConversations([...selectedIds.value])
    ElMessage.success(`已删除 ${result.deleted} 个会话`)
    tableRef.value?.clearSelection()
    selectedIds.value = []
    await invalidateConversationQueries()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    batchDeleting.value = false
  }
}

async function handleDeleteConversation(row: AiConversation): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `确认删除会话「${row.title}」？对话消息与待确认操作会一并删除且无法恢复。`,
      '删除会话',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingId.value = row.id
  try {
    await deleteAiConversation(row.id)
    ElMessage.success('会话已删除')
    tableRef.value?.clearSelection()
    selectedIds.value = []
    await invalidateConversationQueries()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    deletingId.value = null
  }
}
</script>

<style scoped>
.ai-manage-page {
  gap: 16px;
}

.tab-alert {
  margin-bottom: 12px;
}

.ai-manage-tabs :deep(.el-tabs__header) {
  margin-bottom: 16px;
}

.config-status {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
}

.config-form {
  max-width: 720px;
}

.config-actions {
  display: flex;
  gap: 10px;
  margin-top: 6px;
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

.conversation-filters {
  padding-bottom: 14px;
  border-bottom: 1px solid var(--dr-border);
}

.filter-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.filter-keyword {
  width: 230px;
}

.filter-model {
  width: 180px;
}

.filter-date-field {
  width: 140px;
}

.filter-date-range {
  width: 270px;
}

.conversation-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  padding: 12px 18px;
  border-bottom: 1px solid var(--dr-border);
  background: var(--dr-surface-2);
}

.selection-info {
  font-size: 12.5px;
  color: var(--dr-text-muted);
}

.selected-count {
  color: var(--dr-primary);
  font-weight: 600;
}

.action-buttons {
  display: flex;
  align-items: center;
  gap: 8px;
}

.conversation-table {
  --el-table-border-color: transparent;
}

.conversation-title-cell {
  color: var(--dr-text);
  font-weight: 550;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.conversation-id-cell {
  margin-top: 2px;
  font-size: 11.5px;
}

.model-tag {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
}

@media (max-width: 900px) {
  .filter-keyword,
  .filter-model,
  .filter-date-field,
  .filter-date-range {
    width: 100%;
  }
}
</style>
