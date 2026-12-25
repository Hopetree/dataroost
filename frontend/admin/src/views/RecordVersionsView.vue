<template>
  <div class="page">
    <div>
      <button class="breadcrumb-back" type="button" @click="goDetail">
        <el-icon><ArrowLeft /></el-icon>
        <span>返回记录详情</span>
      </button>
      <div class="page-heading">
        <div>
          <h1 class="versions-title">
            <span>版本历史</span>
            <span class="mono id-chip">{{ id }}</span>
          </h1>
          <p>
            当前记录为 <span class="mono">rev {{ record?.rev ?? '—' }}</span>。
            恢复历史版本会生成新的 rev 与 seq，不会改写已有历史。
          </p>
        </div>
        <div class="page-actions">
          <el-button :loading="isFetching" @click="refreshAll">
            <el-icon><Refresh /></el-icon>
            <span>刷新</span>
          </el-button>
          <el-button
            type="primary"
            :disabled="selectedRevs.length !== 2"
            :loading="comparing"
            @click="openCompare"
          >
            <el-icon><Switch /></el-icon>
            <span>对比所选（{{ selectedRevs.length }}/2）</span>
          </el-button>
          <el-button @click="goDetail">返回记录详情</el-button>
        </div>
      </div>
    </div>

    <div v-if="conflict !== undefined" class="conflict-panel">
      <div>
        <div class="conflict-title">
          <el-icon><WarningFilled /></el-icon>
          <span>记录已被其他客户端修改（409 rev_mismatch）</span>
        </div>
        <p v-if="conflict" class="conflict-desc">
          服务器当前为 rev {{ conflict.rev }}（{{ conflict.updated_by }}，
          {{ formatDateTime(conflict.updated_at) }}）。要恢复的版本为 rev {{ pendingRestoreRev }}。
        </p>
        <p v-else class="conflict-desc">服务器上该记录已不存在，无法恢复版本。</p>
        <div class="conflict-actions">
          <el-button size="small" @click="refreshCurrentRecord">加载最新记录信息</el-button>
          <el-button
            v-if="conflict && pendingRestoreRev !== null"
            size="small"
            type="warning"
            plain
            :loading="restoring"
            @click="doRestore(pendingRestoreRev, conflict.rev)"
          >
            基于最新 rev {{ conflict.rev }} 重新恢复
          </el-button>
          <el-button size="small" text @click="conflict = undefined">关闭</el-button>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header">
        <h2>历史版本（最新在前）</h2>
        <span class="muted selected-hint">
          {{ selectedRevs.length === 2 ? `将对比 rev ${comparePair[0]}（旧）与 rev ${comparePair[1]}（新）` : '勾选两个版本以对比差异' }}
        </span>
      </div>

      <div v-if="error" class="empty-block">
        <p>加载版本历史失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>

      <el-table v-else v-loading="isLoading" :data="versions" style="width: 100%">
        <el-table-column width="52" align="center">
          <template #default="{ row }">
            <el-checkbox
              :model-value="selectedRevs.includes(row.rev)"
              :disabled="selectedRevs.length >= 2 && !selectedRevs.includes(row.rev)"
              :aria-label="`选择版本 ${row.rev}`"
              @change="toggleSelect(row.rev)"
            />
          </template>
        </el-table-column>
        <el-table-column label="rev" min-width="76" align="right">
          <template #default="{ row }">
            <span class="mono cell-nowrap">#{{ row.rev }}</span>
          </template>
        </el-table-column>
        <el-table-column label="变更" min-width="92">
          <template #default="{ row }">
            <el-tag :type="opTagType(row.op)" size="small" effect="light">{{ opLabel(row.op) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" min-width="84">
          <template #default="{ row }">
            <el-tag v-if="row.deleted" type="danger" size="small" effect="plain">墓碑</el-tag>
            <span v-else class="muted">存活</span>
          </template>
        </el-table-column>
        <el-table-column label="载荷大小" min-width="100" align="right">
          <template #default="{ row }">
            <span :class="{ muted: row.deleted }" class="cell-nowrap">
              {{ row.deleted ? '—' : formatBytes(row.payload_bytes) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="写入时间" min-width="170">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.updated_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作者" min-width="140">
          <template #default="{ row }">
            <el-tag v-if="row.updated_by === 'admin'" type="warning" size="small" effect="plain">admin</el-tag>
            <span v-else class="mono operator cell-nowrap">{{ row.updated_by }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="140" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button size="small" type="primary" text @click="openView(row)">查看</el-button>
              <el-tooltip
                :disabled="!row.deleted"
                content="删除态版本没有可恢复的载荷，请选择删除前的版本"
                placement="top"
              >
                <span>
                  <el-button
                    size="small"
                    text
                    :disabled="row.deleted"
                    :loading="restoring && pendingRestoreRev === row.rev"
                    @click="confirmRestore(row)"
                  >
                    恢复
                  </el-button>
                </span>
              </el-tooltip>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">暂无版本记录</div>
        </template>
      </el-table>

      <div v-if="hasNextPage" class="load-more-bar">
        <el-button :loading="isFetchingNextPage" @click="() => fetchNextPage()">
          加载更早的版本
        </el-button>
      </div>
    </div>

    <el-dialog
      v-model="viewVisible"
      :title="viewMeta ? `版本 rev ${viewMeta.rev}${viewMeta.deleted ? '（墓碑）' : ''}` : '版本内容'"
      width="min(760px, 94vw)"
      destroy-on-close
    >
      <div v-loading="viewLoading">
        <div v-if="viewMeta" class="view-meta muted">
          {{ opLabel(viewMeta.op) }} · {{ formatDateTime(viewMeta.updated_at) }} · {{ viewMeta.updated_by }}
        </div>
        <JsonEditor v-if="viewVisible" v-model="viewText" readonly height="420px" aria-label="历史版本 JSON" />
      </div>
      <template #footer>
        <el-button @click="viewVisible = false">关闭</el-button>
        <el-button
          v-if="viewMeta && !viewMeta.deleted"
          type="primary"
          @click="viewVisible = false; confirmRestore(viewMeta)"
        >
          恢复此版本
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="diffVisible" title="版本对比" width="min(1100px, 94vw)" destroy-on-close>
      <div class="diff-labels">
        <div><span class="label-dot old" /> 旧版本 rev {{ compareData.leftRev }}</div>
        <div><span class="label-dot new" /> 新版本 rev {{ compareData.rightRev }}</div>
      </div>
      <JsonDiff v-if="diffVisible" :left="compareData.leftText" :right="compareData.rightText" height="520px" />
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ArrowLeft, Refresh, Switch, WarningFilled } from '@element-plus/icons-vue'
import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, errorMessage } from '@/api/http'
import { getRecord, getVersion, listVersions, restoreVersion } from '@/api/records'
import type { RecordItem, VersionMeta, VersionOp } from '@/api/types'
import JsonEditor from '@/components/JsonEditor.vue'
import { formatBytes, formatDateTime } from '@/utils/format'
import { prettyJson } from '@/utils/json'
import { newMutationId } from '@/utils/mutation'

const JsonDiff = defineAsyncComponent(() => import('@/components/JsonDiff.vue'))

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

const name = computed(() => String(route.params.name ?? ''))
const id = computed(() => String(route.params.id ?? ''))

const { data: recordData, refetch: refetchRecord } = useQuery({
  queryKey: computed(() => ['record', name.value, id.value] as const),
  queryFn: ({ signal }) => getRecord(name.value, id.value, signal),
})
const record = computed<RecordItem | undefined>(() => recordData.value?.record)

const {
  data: pages,
  isLoading,
  isFetching,
  isFetchingNextPage,
  hasNextPage,
  fetchNextPage,
  error,
  refetch,
} = useInfiniteQuery({
  queryKey: computed(() => ['versions', name.value, id.value] as const),
  queryFn: ({ pageParam, signal }) =>
    listVersions(name.value, id.value, { before_rev: pageParam, limit: 50 }, signal),
  initialPageParam: undefined as number | undefined,
  getNextPageParam: (lastPage) => {
    if (!lastPage.has_more || lastPage.items.length === 0) return undefined
    return lastPage.items[lastPage.items.length - 1].rev
  },
})

const versions = computed<VersionMeta[]>(() => pages.value?.pages.flatMap((page) => page.items) ?? [])

const selectedRevs = ref<number[]>([])
const autoSelectedKey = ref('')

watch(versions, (items) => {
  const key = `${name.value}\u0000${id.value}`
  if (autoSelectedKey.value === key) return
  if (items.length >= 2) {
    selectedRevs.value = [items[1].rev, items[0].rev]
    autoSelectedKey.value = key
  } else if (items.length === 1) {
    selectedRevs.value = []
    autoSelectedKey.value = key
  }
})

watch([name, id], () => {
  selectedRevs.value = []
  autoSelectedKey.value = ''
  conflict.value = undefined
  pendingRestoreRev.value = null
  restoreMutationId.value = null
})

const comparePair = computed<[number, number]>(() => {
  if (selectedRevs.value.length !== 2) return [0, 0]
  const sorted = [...selectedRevs.value].sort((a, b) => a - b)
  return [sorted[0], sorted[1]]
})

function toggleSelect(rev: number): void {
  const index = selectedRevs.value.indexOf(rev)
  if (index >= 0) {
    selectedRevs.value = selectedRevs.value.filter((item) => item !== rev)
  } else if (selectedRevs.value.length < 2) {
    selectedRevs.value = [...selectedRevs.value, rev]
  }
}

function opLabel(op: VersionOp): string {
  if (op === 'put') return '保存'
  if (op === 'delete') return '删除'
  return '恢复'
}

function opTagType(op: VersionOp): 'primary' | 'danger' | 'success' {
  if (op === 'put') return 'primary'
  if (op === 'delete') return 'danger'
  return 'success'
}

function goDetail(): void {
  router.push({ name: 'record-detail', params: { name: name.value, id: id.value } })
}

async function refreshAll(): Promise<void> {
  await Promise.all([refetch(), refetchRecord()])
}

// -- view single version ----------------------------------------------------
const viewVisible = ref(false)
const viewLoading = ref(false)
const viewMeta = ref<VersionMeta | null>(null)
const viewText = ref('')

async function openView(row: VersionMeta): Promise<void> {
  viewMeta.value = row
  viewText.value = ''
  viewVisible.value = true
  viewLoading.value = true
  try {
    const { version } = await getVersion(name.value, id.value, row.rev)
    viewText.value = prettyJson(version.payload)
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    viewLoading.value = false
  }
}

// -- compare -----------------------------------------------------------------
const comparing = ref(false)
const diffVisible = ref(false)
const compareData = ref({
  leftRev: 0,
  rightRev: 0,
  leftText: '',
  rightText: '',
})

async function openCompare(): Promise<void> {
  if (selectedRevs.value.length !== 2) return
  const [older, newer] = comparePair.value
  comparing.value = true
  try {
    const [oldVersion, newVersion] = await Promise.all([
      getVersion(name.value, id.value, older),
      getVersion(name.value, id.value, newer),
    ])
    compareData.value = {
      leftRev: older,
      rightRev: newer,
      leftText: prettyJson(oldVersion.version.payload),
      rightText: prettyJson(newVersion.version.payload),
    }
    diffVisible.value = true
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    comparing.value = false
  }
}

// -- restore -----------------------------------------------------------------
const conflict = ref<RecordItem | null | undefined>(undefined)
const pendingRestoreRev = ref<number | null>(null)
const restoreMutationId = ref<string | null>(null)
const restoring = ref(false)

async function confirmRestore(row: VersionMeta): Promise<void> {
  if (row.deleted) return
  if (!record.value) {
    ElMessage.error('当前记录信息尚未加载，请稍后重试')
    return
  }
  try {
    await ElMessageBox.confirm(
      `将版本 rev ${row.rev} 的载荷恢复为新版本：基于当前 rev ${record.value.rev} 生成新的 rev 与 seq，不会改写已有历史。`,
      '从历史版本恢复',
      {
        type: 'info',
        confirmButtonText: '恢复此版本',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }
  await doRestore(row.rev)
}

async function doRestore(versionRev: number, overrideBaseRev?: number): Promise<void> {
  if (!record.value && overrideBaseRev === undefined) {
    ElMessage.error('当前记录信息尚未加载')
    return
  }
  if (pendingRestoreRev.value !== versionRev) {
    pendingRestoreRev.value = versionRev
    restoreMutationId.value = null
  }
  if (!restoreMutationId.value) restoreMutationId.value = newMutationId()
  restoring.value = true
  try {
    if (overrideBaseRev === undefined && !record.value) return
    const result = await restoreVersion(name.value, id.value, {
      version_rev: versionRev,
      base_rev: overrideBaseRev ?? record.value!.rev,
      mutation_id: restoreMutationId.value,
    })
    restoreMutationId.value = null
    conflict.value = undefined
    pendingRestoreRev.value = null
    ElMessage.success(
      result.replayed ? '已重放之前的恢复结果' : `已恢复版本 rev ${versionRev}，生成新 rev ${result.rev}`,
    )
    if (result.record) {
      queryClient.setQueryData(['record', name.value, id.value], result.record)
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['versions', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['record', name.value, id.value] }),
      queryClient.invalidateQueries({ queryKey: ['records', name.value] }),
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    if (err instanceof ApiError && err.isConflict) {
      conflict.value = err.current ?? null
      restoreMutationId.value = null
      ElMessage.warning('恢复失败：记录已被其他客户端修改')
    } else {
      ElMessage.error(errorMessage(err))
    }
  } finally {
    restoring.value = false
  }
}

async function refreshCurrentRecord(): Promise<void> {
  try {
    await refetchRecord()
    const latest = record.value
    if (latest) {
      conflict.value = undefined
      ElMessage.success('已加载最新记录信息，可重新选择版本恢复')
    } else {
      conflict.value = null
    }
  } catch (err) {
    ElMessage.error(errorMessage(err))
  }
}
</script>

<style scoped>
.versions-title {
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}

.id-chip {
  padding: 2px 9px;
  border-radius: 8px;
  background: var(--dr-surface-3);
  font-size: 15px;
  font-weight: 600;
  word-break: break-all;
}

.selected-hint {
  font-size: 12.5px;
}

.operator {
  font-size: 12.5px;
  color: var(--dr-text-muted);
}

.load-more-bar {
  display: flex;
  justify-content: center;
  padding: 14px 20px;
  border-top: 1px solid var(--dr-border);
}

.view-meta {
  margin-bottom: 8px;
  font-size: 12.5px;
}

.conflict-panel {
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

.label-dot.old {
  background: #f87171;
}

.label-dot.new {
  background: #4ade80;
}
</style>
