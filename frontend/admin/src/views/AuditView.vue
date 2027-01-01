<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>审计日志</h1>
        <p>
          展示 <code>change_log</code> 中的全局操作时间线（保留期默认 30 天），按全局序号倒序排列；支持按集合、操作类型与操作者筛选。
        </p>
      </div>
      <div class="page-actions">
        <el-button :loading="loading" @click="refresh">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
      </div>
    </div>

    <div class="panel">
      <div class="audit-filter-bar">
        <el-input
          v-model="filters.collection"
          class="audit-filter audit-filter-collection"
          placeholder="集合名（精确匹配）"
          clearable
          @keyup.enter="applyFilters"
        />
        <el-select v-model="filters.op" class="audit-filter-select" placeholder="全部操作" clearable>
          <el-option label="写入（put）" value="put" />
          <el-option label="删除（delete）" value="delete" />
          <el-option label="恢复（restore）" value="restore" />
        </el-select>
        <el-input
          v-model="filters.actor"
          class="audit-filter audit-filter-actor"
          placeholder="操作者（admin / ai / import / cl_...）"
          title="可输入 admin、ai、import 或客户端 ID（cl_ 开头）"
          clearable
          @keyup.enter="applyFilters"
        />
        <el-button type="primary" @click="applyFilters">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>

      <div v-if="error" class="empty-block">
        <p>加载审计日志失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="refresh">重试</el-button>
      </div>

      <el-table v-else v-loading="loading" :data="items" style="width: 100%">
        <el-table-column label="时间" min-width="175">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="全局序号" min-width="96">
          <template #default="{ row }">
            <span class="mono muted cell-nowrap">#{{ row.seq }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="86">
          <template #default="{ row }">
            <el-tag :type="opTagType(row.op)" size="small" effect="light">
              {{ opLabel(row.op) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="集合" min-width="180">
          <template #default="{ row }">
            <router-link
              v-if="row.collection !== '__collection_deleted__'"
              class="id-link mono"
              :to="{ name: 'records', params: { name: row.collection } }"
            >
              {{ row.collection }}
            </router-link>
            <span v-else class="mono muted">{{ row.collection }}</span>
          </template>
        </el-table-column>
        <el-table-column label="记录 ID" min-width="200">
          <template #default="{ row }">
            <router-link
              class="id-link mono"
              :to="{ name: 'record-detail', params: { name: row.collection, id: row.record_id } }"
            >
              {{ row.record_id }}
            </router-link>
          </template>
        </el-table-column>
        <el-table-column label="版本号" min-width="84">
          <template #default="{ row }">
            <span class="mono cell-nowrap">#{{ row.rev }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作者" min-width="150">
          <template #default="{ row }">
            <el-tag
              v-if="row.actor === 'admin' || row.actor === 'ai' || row.actor === 'import'"
              :type="actorTagType(row.actor)"
              size="small"
              effect="plain"
            >
              {{ row.actor }}
            </el-tag>
            <span v-else class="mono operator cell-nowrap">{{ row.actor }}</span>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">
            <p v-if="hasActiveFilters">没有符合条件的审计记录。</p>
            <p v-else>暂无审计日志。对集合或记录执行写入、删除、恢复后会出现在这里。</p>
          </div>
        </template>
      </el-table>

      <div v-if="items.length > 0" class="audit-footer">
        <span class="muted">已加载 {{ formatNumber(items.length) }} 条</span>
        <el-button v-if="hasMore" :loading="loadingMore" @click="loadMore">加载更早记录</el-button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, onMounted, reactive, ref } from 'vue'
import { listAuditEntries } from '@/api/audit'
import { errorMessage } from '@/api/http'
import type { AuditEntry } from '@/api/types'
import { formatDateTime, formatNumber } from '@/utils/format'

const PAGE_SIZE = 50
const items = ref<AuditEntry[]>([])
const loading = ref(false)
const loadingMore = ref(false)
const error = ref<unknown>(null)
const hasMore = ref(false)
const nextBeforeSeq = ref<number | null>(null)

const filters = reactive({ collection: '', op: '', actor: '' })
const appliedFilters = reactive({ collection: '', op: '', actor: '' })

const hasActiveFilters = computed(
  () =>
    Boolean(appliedFilters.collection) ||
    Boolean(appliedFilters.op) ||
    Boolean(appliedFilters.actor),
)

function opLabel(op: AuditEntry['op']): string {
  if (op === 'put') return '写入'
  if (op === 'delete') return '删除'
  return '恢复'
}

function opTagType(op: AuditEntry['op']): 'success' | 'danger' | 'warning' {
  if (op === 'put') return 'success'
  if (op === 'delete') return 'danger'
  return 'warning'
}

function actorTagType(actor: string): 'warning' | 'primary' | 'info' {
  if (actor === 'admin') return 'warning'
  if (actor === 'ai') return 'primary'
  return 'info'
}

async function loadPage(reset: boolean): Promise<void> {
  if (reset) {
    loading.value = true
    error.value = null
  } else {
    loadingMore.value = true
  }
  try {
    const result = await listAuditEntries({
      limit: PAGE_SIZE,
      before_seq: reset ? null : nextBeforeSeq.value,
      collection: appliedFilters.collection.trim(),
      op: appliedFilters.op as AuditEntry['op'] | '',
      actor: appliedFilters.actor.trim(),
    })
    items.value = reset ? result.items : [...items.value, ...result.items]
    hasMore.value = result.has_more
    nextBeforeSeq.value = result.next_before_seq
  } catch (err) {
    if (reset) {
      error.value = err
    } else {
      ElMessage.error(errorMessage(err))
    }
  } finally {
    loading.value = false
    loadingMore.value = false
  }
}

function applyFilters(): void {
  appliedFilters.collection = filters.collection.trim()
  appliedFilters.op = filters.op
  appliedFilters.actor = filters.actor.trim()
  void loadPage(true)
}

function resetFilters(): void {
  filters.collection = ''
  filters.op = ''
  filters.actor = ''
  applyFilters()
}

function refresh(): void {
  void loadPage(true)
}

function loadMore(): void {
  if (!hasMore.value || loadingMore.value) return
  void loadPage(false)
}

onMounted(() => {
  void loadPage(true)
})
</script>

<style scoped>
.audit-filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--dr-border);
  background: var(--dr-surface-2);
}

.audit-filter {
  max-width: 100%;
}

.audit-filter-collection {
  width: 220px;
}

.audit-filter-select {
  width: 160px;
  max-width: 100%;
}

.audit-filter-actor {
  width: 300px;
}

.audit-footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 14px 0 4px;
}

.operator {
  font-size: 12px;
}

@media (max-width: 720px) {
  .audit-filter-collection,
  .audit-filter-select,
  .audit-filter-actor {
    width: 100%;
  }
}
</style>
