<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>客户端</h1>
        <p>每个浏览器扩展、单 HTML 应用或其他接入方使用独立 Token，并按需限制可访问的集合白名单。</p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>
          <span>新建客户端</span>
        </el-button>
      </div>
    </div>

    <div class="panel">
      <div v-if="error" class="empty-block">
        <p>加载客户端失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>
      <el-table v-else v-loading="isLoading" :data="clients" class="clients-table" style="width: 100%">
        <el-table-column label="名称" min-width="240">
          <template #default="{ row }">
            <div class="client-name">{{ row.name }}</div>
            <div class="mono muted client-id">{{ row.id }}</div>
          </template>
        </el-table-column>
        <el-table-column label="类型" min-width="118">
          <template #default="{ row }">
            <el-tag :type="kindTagType(row.kind)" size="small" effect="light">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="集合范围" min-width="200">
          <template #default="{ row }">
            <div v-if="row.collections === null" class="tag-row collection-tags">
              <el-tag type="info" size="small" effect="plain">全部集合</el-tag>
            </div>
            <div v-else-if="row.collections.length === 0" class="tag-row collection-tags">
              <el-tag type="danger" size="small" effect="plain">无可用集合</el-tag>
            </div>
            <div v-else class="tag-row collection-tags">
              <el-tag
                v-for="item in row.collections"
                :key="item"
                size="small"
                effect="plain"
                :title="item"
              >
                {{ item }}
              </el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="Token 提示" min-width="108">
          <template #default="{ row }">
            <span class="mono token-hint cell-nowrap">{{ row.token_hint }}…</span>
          </template>
        </el-table-column>
        <el-table-column label="状态 / 有效期" min-width="156">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row)" size="small" effect="light">
              {{ statusLabel(row) }}
            </el-tag>
            <div class="muted expiry-text cell-nowrap">{{ expiryLabel(row) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="最近活跃" min-width="164">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.last_seen_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="164">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="198" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <template v-if="!row.revoked_at">
                <el-button
                  size="small"
                  type="primary"
                  text
                  :disabled="isExpired(row)"
                  :loading="rotatingId === row.id"
                  :title="isExpired(row) ? 'Token 已过期，请先修改有效期' : undefined"
                  @click="handleRotate(row)"
                >
                  轮换 Token
                </el-button>
                <el-button size="small" text @click="openExpiry(row)">有效期</el-button>
                <el-button
                  size="small"
                  type="danger"
                  text
                  :loading="revokingId === row.id"
                  @click="handleRevoke(row)"
                >
                  吊销
                </el-button>
              </template>
              <el-button
                v-else
                size="small"
                type="danger"
                text
                :loading="deletingId === row.id"
                @click="handleDelete(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">
            <p>还没有客户端 Token。为你的扩展或单 HTML 应用创建一个独立 Token 后即可开始同步。</p>
            <el-button type="primary" @click="openCreate">新建客户端</el-button>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog v-model="createVisible" title="新建客户端" width="560px" :close-on-click-modal="false">
      <el-form ref="formRef" :model="form" :rules="rules" label-position="top">
        <el-form-item label="名称" prop="name">
          <el-input v-model="form.name" placeholder="例如 页面滚动按钮扩展 / 待办单页应用" maxlength="100" />
        </el-form-item>
        <el-form-item label="类型" prop="kind">
          <el-radio-group v-model="form.kind">
            <el-radio-button value="extension">浏览器扩展</el-radio-button>
            <el-radio-button value="app">单 HTML 应用</el-radio-button>
            <el-radio-button value="other">其他</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="有效期">
          <el-radio-group v-model="expiryMode">
            <el-radio-button
              v-for="option in EXPIRY_OPTIONS"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </el-radio-button>
          </el-radio-group>
          <div v-if="expiryMode === 'custom'" class="custom-expiry">
            <el-date-picker
              v-model="customExpiry"
              type="datetime"
              placeholder="选择到期时间（必须晚于当前时间）"
              :disabled-date="disablePastDate"
              style="width: 100%"
            />
          </div>
          <div class="form-hint muted">
            不设置则永不过期；到期后 Token 自动失效，可在此修改有效期或吊销后删除。
          </div>
        </el-form-item>
        <el-form-item label="集合权限">
          <el-radio-group v-model="scopeMode">
            <el-radio value="all">允许所有集合（含未来新建）</el-radio>
            <el-radio value="selected">仅允许指定集合</el-radio>
          </el-radio-group>
          <div v-if="scopeMode === 'selected'" class="scope-select">
            <el-select
              v-model="form.collections"
              multiple
              filterable
              placeholder="选择一个或多个已有集合"
              style="width: 100%"
            >
              <el-option
                v-for="item in collectionOptions"
                :key="item.name"
                :label="`${item.name}（${item.mode}）`"
                :value="item.name"
              />
            </el-select>
            <div v-if="collectionOptions.length === 0" class="form-hint muted">
              当前还没有集合，请先到「集合管理」创建集合，或选择“允许所有集合”。
            </div>
            <div v-else class="form-hint muted">白名单外的集合请求会返回 403，且不会泄露集合是否存在。</div>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建并生成 Token</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="expiryVisible" title="修改有效期" width="500px" :close-on-click-modal="false">
      <p v-if="expiryClient" class="expiry-dialog-desc muted">
        客户端 <strong>{{ expiryClient.name }}</strong>（{{ expiryClient.token_hint }}…）
        <template v-if="expiryClient.expires_at">
          · 当前到期时间：{{ formatDateTime(expiryClient.expires_at) }}
        </template>
        <template v-else>· 当前为永不过期</template>
      </p>
      <el-form label-position="top">
        <el-form-item label="新的有效期">
          <el-radio-group v-model="expiryEditMode">
            <el-radio-button
              v-for="option in EXPIRY_OPTIONS"
              :key="option.value"
              :value="option.value"
            >
              {{ option.label }}
            </el-radio-button>
          </el-radio-group>
          <div v-if="expiryEditMode === 'custom'" class="custom-expiry">
            <el-date-picker
              v-model="expiryCustom"
              type="datetime"
              placeholder="选择到期时间（必须晚于当前时间）"
              :disabled-date="disablePastDate"
              style="width: 100%"
            />
          </div>
          <div class="form-hint muted">保存后立即生效；过期的 Token 改为未来时间后可重新使用。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="expiryVisible = false">取消</el-button>
        <el-button type="primary" :loading="expirySaving" @click="submitExpiry">保存有效期</el-button>
      </template>
    </el-dialog>

    <OneTimeTokenDialog
      v-model="tokenVisible"
      :token="issuedToken"
      :client-name="issuedClientName"
      :token-hint="issuedTokenHint"
      :title="issuedTitle"
      :note="issuedNote"
    />
  </div>
</template>

<script setup lang="ts">
import { Plus, Refresh } from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { listCollections } from '@/api/collections'
import {
  createClient,
  deleteClient,
  listClients,
  revokeClient,
  rotateClient,
  updateClientExpiry,
} from '@/api/clients'
import { errorMessage } from '@/api/http'
import type { ClientInfo } from '@/api/types'
import OneTimeTokenDialog from '@/components/OneTimeTokenDialog.vue'
import { formatDateTime } from '@/utils/format'

type ExpiryMode = 'never' | '1' | '7' | '30' | '90' | 'custom'

const EXPIRY_OPTIONS: Array<{ value: ExpiryMode; label: string }> = [
  { value: 'never', label: '永不过期' },
  { value: '1', label: '1 天' },
  { value: '7', label: '7 天' },
  { value: '30', label: '30 天' },
  { value: '90', label: '90 天' },
  { value: 'custom', label: '自定义' },
]

const queryClient = useQueryClient()
const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['clients'],
  queryFn: ({ signal }) => listClients(signal),
})
const clients = computed<ClientInfo[]>(() => data.value?.clients ?? [])

const { data: collectionsData } = useQuery({
  queryKey: ['collections'],
  queryFn: ({ signal }) => listCollections(signal),
})
const collectionOptions = computed(() => collectionsData.value?.collections ?? [])

function kindLabel(kind: ClientInfo['kind']): string {
  if (kind === 'extension') return '浏览器扩展'
  if (kind === 'app') return '单 HTML 应用'
  return '其他'
}

function kindTagType(kind: ClientInfo['kind']): 'warning' | 'success' | 'info' {
  if (kind === 'extension') return 'warning'
  if (kind === 'app') return 'success'
  return 'info'
}

const nowMs = ref(Date.now())
let clockTimer: number | undefined
onMounted(() => {
  clockTimer = window.setInterval(() => {
    nowMs.value = Date.now()
  }, 30_000)
})
onUnmounted(() => {
  if (clockTimer !== undefined) window.clearInterval(clockTimer)
})

function isExpired(client: ClientInfo): boolean {
  if (!client.expires_at) return false
  const timestamp = new Date(client.expires_at).getTime()
  return Number.isFinite(timestamp) && timestamp <= nowMs.value
}

function statusLabel(client: ClientInfo): string {
  if (client.revoked_at) return '已吊销'
  if (isExpired(client)) return '已过期'
  return '正常'
}

function statusTagType(client: ClientInfo): 'danger' | 'warning' | 'success' {
  if (client.revoked_at) return 'danger'
  if (isExpired(client)) return 'warning'
  return 'success'
}

function expiryLabel(client: ClientInfo): string {
  if (!client.expires_at) return '永不过期'
  return `至 ${formatDateTime(client.expires_at)}`
}

function disablePastDate(date: Date): boolean {
  const startOfToday = new Date()
  startOfToday.setHours(0, 0, 0, 0)
  return date.getTime() < startOfToday.getTime()
}

function computeExpiresAt(
  mode: ExpiryMode,
  custom: Date | null,
): { value: string | null; error?: string } {
  if (mode === 'never') return { value: null }
  if (mode === 'custom') {
    if (!custom) return { value: null, error: '请选择自定义到期时间' }
    const timestamp = (custom instanceof Date ? custom : new Date(custom)).getTime()
    if (!Number.isFinite(timestamp)) return { value: null, error: '自定义到期时间无效' }
    if (timestamp <= Date.now()) return { value: null, error: '到期时间必须晚于当前时间' }
    return { value: new Date(timestamp).toISOString() }
  }
  const days = Number(mode)
  return { value: new Date(Date.now() + days * 86_400_000).toISOString() }
}

const createVisible = ref(false)
const creating = ref(false)
const formRef = ref<FormInstance>()
const scopeMode = ref<'all' | 'selected'>('all')
const expiryMode = ref<ExpiryMode>('never')
const customExpiry = ref<Date | null>(null)
const form = reactive<{
  name: string
  kind: ClientInfo['kind']
  collections: string[]
}>({
  name: '',
  kind: 'app',
  collections: [],
})

const rules: FormRules = {
  name: [
    { required: true, message: '请输入客户端名称', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (!value || !value.trim()) callback(new Error('名称不能只包含空白字符'))
        else callback()
      },
      trigger: 'blur',
    },
  ],
}

function openCreate(): void {
  form.name = ''
  form.kind = 'app'
  form.collections = []
  scopeMode.value = 'all'
  expiryMode.value = 'never'
  customExpiry.value = null
  createVisible.value = true
  formRef.value?.clearValidate()
}

const tokenVisible = ref(false)
const issuedToken = ref('')
const issuedClientName = ref('')
const issuedTokenHint = ref('')
const issuedTitle = ref('客户端 Token')
const issuedNote = ref('')

function showIssuedToken(client: ClientInfo, token: string, title: string, note: string): void {
  issuedToken.value = token
  issuedClientName.value = client.name
  issuedTokenHint.value = `${client.id} · ${client.token_hint}…`
  issuedTitle.value = title
  issuedNote.value = note
  tokenVisible.value = true
}

async function submitCreate(): Promise<void> {
  const formEl = formRef.value
  if (!formEl) return
  const valid = await formEl.validate().catch(() => false)
  if (!valid) return
  if (scopeMode.value === 'selected' && form.collections.length === 0) {
    ElMessage.warning('请至少选择一个允许访问的集合，或改为允许所有集合')
    return
  }
  const expiry = computeExpiresAt(expiryMode.value, customExpiry.value)
  if (expiry.error) {
    ElMessage.warning(expiry.error)
    return
  }
  creating.value = true
  try {
    const result = await createClient({
      name: form.name.trim(),
      kind: form.kind,
      collections: scopeMode.value === 'all' ? null : [...form.collections],
      expires_at: expiry.value,
    })
    createVisible.value = false
    showIssuedToken(
      result.client,
      result.token,
      '客户端已创建',
      '请将 Token 写入对应扩展或单 HTML 应用的 SDK 配置。该 Token 不会再次显示明文。',
    )
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['clients'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

const rotatingId = ref<string | null>(null)
const revokingId = ref<string | null>(null)
const deletingId = ref<string | null>(null)

const expiryVisible = ref(false)
const expiryClient = ref<ClientInfo | null>(null)
const expiryEditMode = ref<ExpiryMode>('never')
const expiryCustom = ref<Date | null>(null)
const expirySaving = ref(false)

function openExpiry(client: ClientInfo): void {
  expiryClient.value = client
  if (client.expires_at) {
    expiryEditMode.value = 'custom'
    expiryCustom.value = new Date(client.expires_at)
  } else {
    expiryEditMode.value = 'never'
    expiryCustom.value = null
  }
  expiryVisible.value = true
}

async function submitExpiry(): Promise<void> {
  if (!expiryClient.value || expirySaving.value) return
  const expiry = computeExpiresAt(expiryEditMode.value, expiryCustom.value)
  if (expiry.error) {
    ElMessage.warning(expiry.error)
    return
  }
  expirySaving.value = true
  try {
    await updateClientExpiry(expiryClient.value.id, expiry.value)
    ElMessage.success('有效期已更新')
    expiryVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['clients'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    expirySaving.value = false
  }
}

async function handleRotate(client: ClientInfo): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `轮换后，${client.name} 的旧 Token 会立即失效，需要把新 Token 更新到对应应用或扩展中。`,
      '轮换 Token',
      { type: 'warning', confirmButtonText: '轮换 Token', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  rotatingId.value = client.id
  try {
    const result = await rotateClient(client.id)
    showIssuedToken(
      result.client,
      result.token,
      '新的客户端 Token',
      '旧 Token 已立即失效；请尽快更新到对应应用或扩展中。',
    )
    await queryClient.invalidateQueries({ queryKey: ['clients'] })
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    rotatingId.value = null
  }
}

async function handleRevoke(client: ClientInfo): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `吊销后，${client.name} 的 Token 将立即无法调用同步 API，且无法再轮换恢复（需要新建客户端）。`,
      '吊销客户端',
      { type: 'warning', confirmButtonText: '确认吊销', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  revokingId.value = client.id
  try {
    await revokeClient(client.id)
    ElMessage.success('客户端已吊销')
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['clients'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    revokingId.value = null
  }
}

async function handleDelete(client: ClientInfo): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除后，客户端“${client.name}”及其 Token 记录将被永久移除，无法恢复。`,
      '删除客户端',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingId.value = client.id
  try {
    await deleteClient(client.id)
    ElMessage.success('客户端已删除')
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['clients'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    deletingId.value = null
  }
}
</script>

<style scoped>
.clients-table :deep(.cell) {
  padding-left: 10px;
  padding-right: 10px;
}

.collection-tags {
  min-width: 0;
  gap: 5px;
}

.collection-tags :deep(.el-tag) {
  display: inline-block;
  max-width: 100%;
  height: auto;
  min-height: 22px;
  padding: 2px 7px;
  line-height: 1.4;
  white-space: normal;
  overflow-wrap: anywhere;
  word-break: break-word;
  text-align: left;
  vertical-align: top;
}

.client-name {
  font-weight: 600;
  overflow-wrap: anywhere;
}

.client-id {
  font-size: 11.5px;
}

.token-hint {
  font-size: 12.5px;
  color: var(--dr-text-secondary);
}

.expiry-text {
  margin-top: 2px;
  font-size: 11.5px;
}

.expiry-dialog-desc {
  margin: 0 0 14px;
  line-height: 1.7;
}

.custom-expiry {
  width: 100%;
  margin-top: 10px;
}

.scope-select {
  width: 100%;
  margin-top: 10px;
}

.form-hint {
  font-size: 12px;
  line-height: 1.5;
  margin-top: 4px;
}
</style>
