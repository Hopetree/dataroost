<template>
  <div class="page">
    <div>
      <button class="breadcrumb-back" type="button" @click="goBack">
        <el-icon><ArrowLeft /></el-icon>
        <span>返回 {{ name }} 记录列表</span>
      </button>

      <div class="page-heading">
        <div>
          <h1 class="record-title">
            <span class="mono">{{ id }}</span>
            <el-tag v-if="record?.deleted" type="danger" size="small">墓碑</el-tag>
            <el-tag v-else-if="record" type="success" size="small">存活</el-tag>
            <el-tag v-if="collection" :type="collection.mode === 'doc' ? 'primary' : 'success'" size="small" effect="plain">
              {{ collection.mode }}
            </el-tag>
          </h1>
          <p>
            基于 <span class="mono">版本号 #{{ record?.rev ?? '—' }}</span> 编辑；
            保存与删除都使用乐观锁，不会静默覆盖其他客户端的修改。
          </p>
        </div>
        <div class="page-actions">
          <el-button :loading="isFetching" @click="handleRefresh">
            <el-icon><Refresh /></el-icon>
            <span>刷新</span>
          </el-button>
          <el-button @click="goVersions">
            <el-icon><Clock /></el-icon>
            <span>版本历史</span>
          </el-button>
          <el-button :disabled="!dirty || saving" @click="resetEditor">重置</el-button>
          <el-button type="primary" :loading="saving" :disabled="!record" @click="handleSave()">
            {{ record?.deleted ? '恢复为存活记录' : '保存' }}
          </el-button>
          <el-button
            type="danger"
            plain
            :loading="deleting"
            :disabled="!record || record.deleted"
            @click="handleDelete"
          >
            删除
          </el-button>
        </div>
      </div>
    </div>

    <div v-if="conflict !== undefined" class="conflict-panel">
      <div class="conflict-main">
        <div class="conflict-title">
          <el-icon><WarningFilled /></el-icon>
          <span>记录已被其他客户端修改（409 rev_mismatch）</span>
        </div>
        <p v-if="conflict" class="conflict-desc">
          服务器当前为 <strong>版本号 #{{ conflict.rev }}</strong>，最近更新于
          {{ formatDateTime(conflict.updated_at) }}（{{ conflict.updated_by }}）。
          你的本地修改尚未保存。可以加载最新版本、先对比差异，或显式以最新版本为基础覆盖保存。
        </p>
        <p v-else class="conflict-desc">服务器上该记录已不存在（可能已删除并被清理）。</p>
        <div class="conflict-actions">
          <el-button size="small" type="primary" @click="loadLatest">加载最新版本（放弃本地修改）</el-button>
          <el-button size="small" @click="openDiff">对比差异</el-button>
          <el-button v-if="conflict" size="small" type="warning" plain @click="handleSave(conflict.rev)">
            以最新版本为基础重新保存
          </el-button>
          <el-button size="small" text @click="dismissConflict">关闭提示</el-button>
        </div>
      </div>
      <div v-if="conflict" class="conflict-preview">
        <div class="section-title">服务器当前载荷</div>
        <pre class="json-preview">{{ prettyJson(conflict.payload) }}</pre>
      </div>
    </div>

    <div v-if="error && !record" class="panel">
      <el-result
        :icon="isNotFound ? 'warning' : 'error'"
        :title="isNotFound ? '记录不存在' : '加载记录失败'"
        :sub-title="isNotFound ? '该记录可能从未创建，或已被清理。' : errorMessage(error)"
      >
        <template #extra>
          <el-button @click="goBack">返回记录列表</el-button>
          <el-button v-if="!isNotFound" type="primary" @click="() => refetch()">重试</el-button>
        </template>
      </el-result>
    </div>

    <div v-else class="detail-grid">
      <section class="panel editor-panel">
        <div class="panel-header">
          <h2>JSON 载荷</h2>
          <div class="tag-row">
            <el-tag v-if="dirty" type="warning" size="small" effect="light">未保存修改</el-tag>
            <el-tag v-else type="info" size="small" effect="plain">已与版本号 #{{ record?.rev ?? '—' }} 同步</el-tag>
          </div>
        </div>
        <div v-if="record?.deleted" class="tombstone-banner">
          该记录当前为墓碑（已删除）。保存会把下方 JSON 作为新载荷，基于墓碑版本生成新的存活版本；旧历史不会被改写。
        </div>
        <div class="editor-body">
          <JsonEditor
            v-if="record"
            v-model="editorText"
            height="480px"
            :aria-label="`记录 ${id} 的 JSON 载荷`"
          />
          <el-skeleton v-else animated :rows="10" />
        </div>
      </section>

      <aside class="side-column">
        <section class="panel">
          <div class="panel-header">
            <h2>记录信息</h2>
          </div>
          <div class="panel-body">
            <dl v-if="record" class="kv-list">
              <dt>集合</dt>
              <dd>
                <router-link class="id-link" :to="{ name: 'records', params: { name } }">{{ name }}</router-link>
              </dd>
              <dt>记录 ID</dt>
              <dd class="mono">{{ record.id }}</dd>
              <dt>状态</dt>
              <dd>
                <el-tag :type="record.deleted ? 'danger' : 'success'" size="small" effect="light">
                  {{ record.deleted ? '墓碑' : '存活' }}
                </el-tag>
              </dd>
              <dt>版本号</dt>
              <dd class="mono">#{{ record.rev }}</dd>
              <dt>全局序号</dt>
              <dd class="mono">#{{ record.seq }}</dd>
              <dt>最近更新</dt>
              <dd>{{ formatDateTime(record.updated_at) }}</dd>
              <dt>更新者</dt>
              <dd>
                <el-tag v-if="record.updated_by === 'admin'" type="warning" size="small" effect="plain">admin</el-tag>
                <span v-else class="mono">{{ record.updated_by }}</span>
              </dd>
            </dl>
            <el-skeleton v-else animated :rows="6" />
          </div>
        </section>

        <section class="panel tips-panel">
          <div class="panel-header">
            <h2>操作提示</h2>
          </div>
          <div class="panel-body tips">
            <p>保存前会在本地校验 JSON 语法；格式错误不会提交到服务端。</p>
            <p>删除不会物理抹除数据，而是生成一个墓碑版本，可在版本历史中恢复删除前的版本。</p>
            <p>历史版本恢复同样会生成新的版本号与全局序号，不会改写已有历史。</p>
            <el-button class="versions-button" @click="goVersions">
              <el-icon><Clock /></el-icon>
              <span>查看全部历史版本</span>
            </el-button>
          </div>
        </section>
      </aside>
    </div>

    <el-dialog v-model="diffVisible" title="本地未保存修改 vs 服务器当前版本" width="min(1100px, 94vw)" destroy-on-close>
      <div v-if="conflict !== undefined" class="diff-labels">
        <div>
          <span class="label-dot local" /> 本地未保存（左）
        </div>
        <div>
          <span class="label-dot server" /> 服务器当前版本号 #{{ conflict?.rev ?? '—' }}（右）
        </div>
      </div>
      <JsonDiff v-if="diffVisible" :left="diffLeft" :right="diffRight" height="520px" />
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ArrowLeft, Clock, Refresh, WarningFilled } from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listCollections } from '@/api/collections'
import { ApiError, errorMessage } from '@/api/http'
import { deleteRecord, getRecord, putRecord } from '@/api/records'
import type { JsonValue, RecordItem } from '@/api/types'
import JsonEditor from '@/components/JsonEditor.vue'
import { formatDateTime } from '@/utils/format'
import { jsonEqualText, parseJsonText, prettyJson } from '@/utils/json'
import { newMutationId } from '@/utils/mutation'

const JsonDiff = defineAsyncComponent(() => import('@/components/JsonDiff.vue'))

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

const name = computed(() => String(route.params.name ?? ''))
const id = computed(() => String(route.params.id ?? ''))

const { data: collectionsData } = useQuery({
  queryKey: ['collections'],
  queryFn: ({ signal }) => listCollections(signal),
})
const collection = computed(() =>
  collectionsData.value?.collections.find((item) => item.name === name.value),
)

const { data, isFetching, error, refetch } = useQuery({
  queryKey: computed(() => ['record', name.value, id.value] as const),
  queryFn: ({ signal }) => getRecord(name.value, id.value, signal),
})
const record = computed<RecordItem | undefined>(() => data.value?.record)
const isNotFound = computed(() => error.value instanceof ApiError && error.value.status === 404)

const editorText = ref('')
const baseline = ref('')
const dirty = computed(() => !jsonEqualText(editorText.value, baseline.value))
const saving = ref(false)
const deleting = ref(false)
const saveMutationId = ref<string | null>(null)
const deleteMutationId = ref<string | null>(null)
const conflict = ref<RecordItem | null | undefined>(undefined)

function loadIntoEditor(next: RecordItem): void {
  const text = prettyJson(next.payload)
  editorText.value = text
  baseline.value = text
}

watch(
  record,
  (next, previous) => {
    if (!next) return
    const switchedRecord =
      !previous || previous.collection !== next.collection || previous.id !== next.id
    if (switchedRecord || (!dirty.value && previous.rev !== next.rev)) {
      loadIntoEditor(next)
      conflict.value = undefined
      saveMutationId.value = null
      deleteMutationId.value = null
    }
  },
  { immediate: true },
)

function resetEditor(): void {
  editorText.value = baseline.value
  saveMutationId.value = null
}

function goBack(): void {
  router.push({ name: 'records', params: { name: name.value } })
}

function goVersions(): void {
  router.push({ name: 'record-versions', params: { name: name.value, id: id.value } })
}

async function handleRefresh(): Promise<void> {
  await refetch()
  if (!dirty.value && record.value) loadIntoEditor(record.value)
}

async function handleSave(overrideBaseRev?: number): Promise<void> {
  if (!record.value) return
  if (overrideBaseRev === undefined && !dirty.value && !record.value.deleted) {
    ElMessage.info('没有需要保存的修改')
    return
  }
  const parsed = parseJsonText(editorText.value)
  if (!parsed.ok) {
    ElMessage.error(parsed.message)
    return
  }
  if (overrideBaseRev !== undefined) saveMutationId.value = null
  if (!saveMutationId.value) saveMutationId.value = newMutationId()
  saving.value = true
  try {
    const result = await putRecord(name.value, id.value, {
      base_rev: overrideBaseRev ?? record.value.rev,
      payload: parsed.value as JsonValue,
      mutation_id: saveMutationId.value,
    })
    conflict.value = undefined
    saveMutationId.value = null
    deleteMutationId.value = null
    ElMessage.success(result.replayed ? '已重放之前的保存结果' : `已保存为版本号 #${result.rev}`)
    if (result.record) {
      queryClient.setQueryData(['record', name.value, id.value], result.record)
      loadIntoEditor(result.record)
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['record', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['records', name.value] }),
      queryClient.invalidateQueries({ queryKey: ['versions', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    if (err instanceof ApiError && err.isConflict) {
      conflict.value = err.current ?? null
      saveMutationId.value = null
      ElMessage.warning('保存失败：记录已被其他客户端修改')
    } else {
      ElMessage.error(errorMessage(err))
    }
  } finally {
    saving.value = false
  }
}

async function handleDelete(): Promise<void> {
  const current = record.value
  if (!current || current.deleted) return
  try {
    await ElMessageBox.confirm(
      `确定删除记录 ${current.id} 吗？删除会生成新的墓碑版本，历史版本仍可查看与恢复。`,
      '删除记录',
      {
        type: 'warning',
        confirmButtonText: '确认删除',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  if (!deleteMutationId.value) deleteMutationId.value = newMutationId()
  deleting.value = true
  try {
    const result = await deleteRecord(name.value, id.value, {
      base_rev: current.rev,
      mutation_id: deleteMutationId.value,
    })
    deleteMutationId.value = null
    saveMutationId.value = null
    conflict.value = undefined
    ElMessage.success(result.replayed ? '已重放之前的删除结果' : '已删除并生成墓碑')
    if (result.record) {
      queryClient.setQueryData(['record', name.value, id.value], result.record)
      loadIntoEditor(result.record)
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['record', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['records', name.value] }),
      queryClient.invalidateQueries({ queryKey: ['versions', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    if (err instanceof ApiError && err.isConflict) {
      conflict.value = err.current ?? null
      deleteMutationId.value = null
      ElMessage.warning('删除失败：记录已被其他客户端修改')
    } else {
      ElMessage.error(errorMessage(err))
    }
  } finally {
    deleting.value = false
  }
}

async function loadLatest(): Promise<void> {
  try {
    await refetch()
    const latest = record.value
    if (latest) {
      loadIntoEditor(latest)
      ElMessage.success('已加载服务器最新版本')
    } else {
      queryClient.removeQueries({ queryKey: ['record', name.value, id.value] })
      ElMessage.warning('服务器上该记录已不存在')
    }
    conflict.value = undefined
    saveMutationId.value = null
    deleteMutationId.value = null
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}

function dismissConflict(): void {
  conflict.value = undefined
}

const diffVisible = ref(false)
const diffLeft = ref('')
const diffRight = ref('')

function openDiff(): void {
  diffLeft.value = editorText.value
  diffRight.value = prettyJson(conflict.value ? conflict.value.payload : null)
  diffVisible.value = true
}
</script>

<style scoped>
.record-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.record-title .mono {
  font-size: 20px;
  word-break: break-all;
}

.detail-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 330px;
  gap: 16px;
  align-items: start;
}

.side-column {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.editor-body {
  padding: 16px 18px 18px;
}

.tombstone-banner {
  margin: 14px 18px 0;
  padding: 10px 12px;
  border-radius: 9px;
  background: rgba(220, 38, 38, 0.08);
  border: 1px solid rgba(220, 38, 38, 0.25);
  color: var(--dr-text-secondary);
  font-size: 12.5px;
  line-height: 1.6;
}

.conflict-panel {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 18px;
  padding: 16px 18px;
  border-radius: var(--dr-radius);
  border: 1px solid rgba(217, 119, 6, 0.4);
  background: rgba(245, 158, 11, 0.09);
}

.conflict-title {
  display: flex;
  align-items: center;
  gap: 7px;
  font-weight: 650;
  color: #b45309;
  font-size: 14px;
}

html.dark .conflict-title {
  color: #fbbf24;
}

.conflict-desc {
  margin: 7px 0 12px;
  font-size: 13px;
  line-height: 1.65;
  color: var(--dr-text-secondary);
}

.conflict-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.conflict-preview .section-title {
  margin-bottom: 6px;
}

.json-preview {
  margin: 0;
  padding: 10px 12px;
  max-height: 190px;
  overflow: auto;
  border-radius: 9px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-size: 12px;
  line-height: 1.55;
}

.tips {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.tips p {
  margin: 0;
  font-size: 12.5px;
  line-height: 1.65;
  color: var(--dr-text-secondary);
}

.versions-button {
  align-self: flex-start;
  margin-top: 2px;
}

.diff-labels {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 10px;
  font-size: 12.5px;
  color: var(--dr-text-secondary);
}

.label-dot {
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-right: 5px;
}

.label-dot.local {
  background: #f87171;
}

.label-dot.server {
  background: #4ade80;
}

@media (max-width: 1100px) {
  .detail-grid,
  .conflict-panel {
    grid-template-columns: 1fr;
  }
}
</style>
