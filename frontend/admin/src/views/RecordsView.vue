<template>
  <div class="page">
    <div>
      <button class="breadcrumb-back" type="button" @click="$router.push({ name: 'collections' })">
        <el-icon><ArrowLeft /></el-icon>
        <span>返回集合列表</span>
      </button>
      <div class="page-heading">
        <div>
          <h1 class="collection-title">
            <span class="mono">{{ collectionName }}</span>
            <el-tag v-if="collection" :type="collection.mode === 'doc' ? 'primary' : 'success'" size="small">
              {{ collection.mode }}
            </el-tag>
            <el-tag v-if="collection" type="info" size="small" effect="plain">
              schema v{{ collection.schema_version }}
            </el-tag>
          </h1>
          <p>
            共 {{ formatNumber(data?.total ?? 0) }} 条匹配记录
            <template v-if="collection">
              · 集合创建于 {{ formatDateTime(collection.created_at) }}
            </template>
          </p>
        </div>
        <div class="page-actions">
          <el-button :loading="isFetching" @click="() => refetch()">
            <el-icon><Refresh /></el-icon>
            <span>刷新</span>
          </el-button>
          <el-button type="primary" @click="openCreateRecord">
            <el-icon><Plus /></el-icon>
            <span>新建记录</span>
          </el-button>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="filter-bar">
        <div class="search-box">
          <el-input
            v-model="qInput"
            placeholder="按记录 ID 前缀搜索（区分大小写）"
            clearable
            @keyup.enter="applySearch"
            @clear="applySearch"
          >
            <template #prefix>
              <el-icon><Search /></el-icon>
            </template>
          </el-input>
          <el-button @click="applySearch">搜索</el-button>
        </div>
        <el-select :model-value="deleted" style="width: 156px" @change="onDeletedChange">
          <el-option label="隐藏墓碑" value="exclude" />
          <el-option label="包含墓碑" value="include" />
          <el-option label="仅看墓碑" value="only" />
        </el-select>
        <div class="toolbar-spacer" />
        <span class="muted table-hint">点击任意行查看详情、编辑 JSON 与历史版本</span>
      </div>

      <div v-if="error" class="empty-block">
        <p>加载记录失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>

      <el-table
        v-else
        v-loading="isLoading"
        :data="rows"
        style="width: 100%"
        row-class-name="record-row"
        @row-click="onRowClick"
      >
        <el-table-column label="记录 ID" min-width="220">
          <template #default="{ row }">
            <router-link
              class="id-link"
              :to="{ name: 'record-detail', params: { name: collectionName, id: row.id } }"
              @click.stop
            >
              {{ row.id }}
            </router-link>
          </template>
        </el-table-column>
        <el-table-column label="状态" min-width="86">
          <template #default="{ row }">
            <el-tag v-if="row.deleted" type="danger" size="small" effect="light">墓碑</el-tag>
            <el-tag v-else type="success" size="small" effect="light">存活</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="rev" min-width="76" align="right">
          <template #default="{ row }"><span class="mono cell-nowrap">#{{ row.rev }}</span></template>
        </el-table-column>
        <el-table-column label="seq" min-width="86" align="right">
          <template #default="{ row }"><span class="mono muted cell-nowrap">#{{ row.seq }}</span></template>
        </el-table-column>
        <el-table-column label="最近更新" min-width="170">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.updated_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="更新者" min-width="140">
          <template #default="{ row }">
            <el-tag v-if="row.updated_by === 'admin'" type="warning" size="small" effect="plain">admin</el-tag>
            <span v-else class="mono operator cell-nowrap">{{ row.updated_by }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="130" fixed="right">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button
                size="small"
                type="primary"
                text
                @click.stop="$router.push({ name: 'record-detail', params: { name: collectionName, id: row.id } })"
              >
                查看
              </el-button>
              <el-button
                size="small"
                text
                @click.stop="$router.push({ name: 'record-versions', params: { name: collectionName, id: row.id } })"
              >
                历史
              </el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">
            <p>
              {{ q ? '没有匹配该前缀的记录。' : '该集合还没有记录。' }}
            </p>
            <el-button v-if="q" @click="clearSearch">清除搜索</el-button>
            <el-button v-else type="primary" @click="openCreateRecord">新建记录</el-button>
          </div>
        </template>
      </el-table>

      <div v-if="data && data.total > 0" class="pagination-bar">
        <el-pagination
          :current-page="page"
          :page-size="limit"
          :page-sizes="[20, 50, 100, 200]"
          :total="data.total"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="onPageChange"
          @size-change="onSizeChange"
        />
      </div>
    </div>

    <el-dialog v-model="createVisible" title="新建记录" width="640px" :close-on-click-modal="false">
      <el-form label-position="top">
        <el-form-item label="记录 ID">
          <el-input v-model="createId" placeholder="例如 task-001" maxlength="200" />
          <div class="form-hint muted">1-200 字节，不能包含 / 和控制字符；区分大小写。</div>
        </el-form-item>
        <el-form-item label="JSON 载荷">
          <JsonEditor v-model="createPayload" height="280px" aria-label="新建记录的 JSON 载荷" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreateRecord">创建（base_rev = 0）</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ArrowLeft, Plus, Refresh, Search } from '@element-plus/icons-vue'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage } from 'element-plus'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { listCollections } from '@/api/collections'
import { errorMessage } from '@/api/http'
import { listRecords, putRecord, type DeletedFilter } from '@/api/records'
import type { CollectionStats, JsonValue, RecordSummary } from '@/api/types'
import JsonEditor from '@/components/JsonEditor.vue'
import { formatDateTime, formatNumber } from '@/utils/format'
import { parseJsonText, prettyJson } from '@/utils/json'
import { newMutationId } from '@/utils/mutation'

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()

const collectionName = computed(() => String(route.params.name ?? ''))

const q = computed(() => (typeof route.query.q === 'string' ? route.query.q : ''))
const deleted = computed<DeletedFilter>(() => {
  const raw = route.query.deleted
  return raw === 'include' || raw === 'only' || raw === 'exclude' ? raw : 'exclude'
})
const limit = computed(() => {
  const parsed = Number(route.query.limit)
  return [20, 50, 100, 200].includes(parsed) ? parsed : 50
})
const page = computed(() => {
  const parsed = Number(route.query.page)
  return Number.isInteger(parsed) && parsed >= 1 ? parsed : 1
})
const offset = computed(() => (page.value - 1) * limit.value)

const { data: collectionsData } = useQuery({
  queryKey: ['collections'],
  queryFn: ({ signal }) => listCollections(signal),
})
const collection = computed<CollectionStats | undefined>(() =>
  collectionsData.value?.collections.find((item) => item.name === collectionName.value),
)

const recordQueryKey = computed(
  () =>
    [
      'records',
      collectionName.value,
      { q: q.value, deleted: deleted.value, offset: offset.value, limit: limit.value },
    ] as const,
)

const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: recordQueryKey,
  queryFn: ({ signal }) =>
    listRecords(
      collectionName.value,
      { q: q.value, deleted: deleted.value, offset: offset.value, limit: limit.value },
      signal,
    ),
  placeholderData: keepPreviousData,
})
const rows = computed<RecordSummary[]>(() => data.value?.items ?? [])

const qInput = ref(q.value)
watch(q, (value) => {
  qInput.value = value
})
watch(collectionName, () => {
  qInput.value = q.value
})

function updateQuery(patch: Record<string, string | number | undefined>): void {
  const next: Record<string, string | number> = {}
  for (const [key, value] of Object.entries({ ...route.query, ...patch })) {
    if (value === undefined || value === null || value === '') continue
    if (key === 'page' && Number(value) <= 1) continue
    if (key === 'deleted' && value === 'exclude') continue
    if (key === 'limit' && Number(value) === 50) continue
    next[key] = value as string | number
  }
  router.replace({ query: next })
}

function applySearch(): void {
  updateQuery({ q: qInput.value.trim(), page: undefined })
}

function clearSearch(): void {
  qInput.value = ''
  updateQuery({ q: undefined, page: undefined })
}

function onDeletedChange(value: DeletedFilter): void {
  updateQuery({ deleted: value, page: undefined })
}

function onPageChange(nextPage: number): void {
  updateQuery({ page: nextPage })
}

function onSizeChange(nextLimit: number): void {
  updateQuery({ limit: nextLimit, page: undefined })
}

function onRowClick(row: RecordSummary): void {
  router.push({ name: 'record-detail', params: { name: collectionName.value, id: row.id } })
}

const createVisible = ref(false)
const creating = ref(false)
const createId = ref('')
const createPayload = ref('{\n  \n}')

function openCreateRecord(): void {
  createId.value = ''
  createPayload.value = prettyJson({})
  createVisible.value = true
}

async function submitCreateRecord(): Promise<void> {
  const id = createId.value.trim()
  if (!id) {
    ElMessage.warning('请输入记录 ID')
    return
  }
  if (id.includes('/')) {
    ElMessage.warning("记录 ID 不能包含 '/'")
    return
  }
  const parsed = parseJsonText(createPayload.value)
  if (!parsed.ok) {
    ElMessage.error(parsed.message)
    return
  }
  creating.value = true
  try {
    const result = await putRecord(collectionName.value, id, {
      base_rev: 0,
      payload: parsed.value as JsonValue,
      mutation_id: newMutationId(),
    })
    ElMessage.success(`记录 ${id} 已创建（rev ${result.rev}）`)
    createVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['records', collectionName.value] }),
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
    await router.push({ name: 'record-detail', params: { name: collectionName.value, id } })
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}
</script>

<style scoped>
.collection-title {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.collection-title .mono {
  font-size: 20px;
}

.filter-bar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 14px 20px;
  border-bottom: 1px solid var(--dr-border);
}

.search-box {
  display: flex;
  gap: 8px;
  min-width: 300px;
}

.table-hint {
  font-size: 12.5px;
}

.operator {
  font-size: 12.5px;
  color: var(--dr-text-muted);
}

:deep(.record-row) {
  cursor: pointer;
}

.form-hint {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  width: 100%;
}

@media (max-width: 720px) {
  .search-box {
    min-width: 0;
    width: 100%;
  }

  .table-hint {
    display: none;
  }
}
</style>
