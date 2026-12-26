<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>集合管理</h1>
        <p>集合是一类数据的命名空间。模式（kv / doc）创建后不可修改，schema_version 仅作为业务提示。</p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>
          <span>新建集合</span>
        </el-button>
      </div>
    </div>

    <div class="panel">
      <div v-if="error" class="empty-block">
        <p>加载集合失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>
      <el-table
        v-else
        v-loading="isLoading"
        :data="collections"
        class="collections-table"
        style="width: 100%"
      >
        <el-table-column label="集合名" min-width="200">
          <template #default="{ row }">
            <router-link class="id-link" :to="{ name: 'records', params: { name: row.name } }">
              {{ row.name }}
            </router-link>
          </template>
        </el-table-column>
        <el-table-column label="模式" min-width="64">
          <template #default="{ row }">
            <el-tag :type="row.mode === 'doc' ? 'primary' : 'success'" effect="light" size="small">
              {{ row.mode }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="schema 版本" min-width="96">
          <template #default="{ row }">
            <span class="mono cell-nowrap">v{{ row.schema_version }}</span>
          </template>
        </el-table-column>
        <el-table-column label="存活记录" min-width="72">
          <template #default="{ row }">{{ formatNumber(row.record_count) }}</template>
        </el-table-column>
        <el-table-column label="墓碑" min-width="56">
          <template #default="{ row }">
            <span :class="{ muted: row.tombstone_count === 0 }">{{ formatNumber(row.tombstone_count) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="数据大小" min-width="90">
          <template #default="{ row }">
            <span
              class="cell-nowrap"
              :class="{ muted: row.size_bytes === 0 }"
              :title="`当前数据 ${formatBytes(row.data_bytes)} · 历史版本 ${formatBytes(row.history_bytes)}`"
            >
              {{ formatBytes(row.size_bytes) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="最近变更" min-width="164">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.last_change_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="244">
          <template #default="{ row }">
            <div class="table-actions">
              <el-button
                size="small"
                type="primary"
                text
                @click="$router.push({ name: 'records', params: { name: row.name } })"
              >
                查看记录
              </el-button>
              <el-button size="small" text @click="openEdit(row)">修改 schema 版本</el-button>
              <el-button
                size="small"
                type="danger"
                text
                :loading="deletingName === row.name"
                @click="handleDelete(row)"
              >
                删除
              </el-button>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">
            <p>还没有集合。创建第一个集合后，客户端就可以开始同步数据了。</p>
            <el-button type="primary" @click="openCreate">新建集合</el-button>
          </div>
        </template>
      </el-table>
    </div>

    <el-dialog v-model="createVisible" title="新建集合" width="520px" :close-on-click-modal="false">
      <el-form ref="createFormRef" :model="createForm" :rules="createRules" label-position="top">
        <el-form-item label="集合名" prop="name">
          <el-input
            v-model="createForm.name"
            placeholder="例如 todo.tasks 或 ext.page-scroll.settings"
            maxlength="64"
            show-word-limit
          />
          <div class="form-hint muted">仅小写字母、数字、点、下划线和连字符，以字母或数字开头，1-64 个字符。</div>
        </el-form-item>
        <el-form-item label="模式" prop="mode">
          <div class="mode-grid">
            <button
              type="button"
              class="mode-card"
              :class="{ active: createForm.mode === 'doc' }"
              @click="createForm.mode = 'doc'"
            >
              <strong>doc · 文档模式</strong>
              <span>整条记录作为一个文档；并发修改用 base_rev 乐观锁，冲突不自动覆盖。</span>
            </button>
            <button
              type="button"
              class="mode-card"
              :class="{ active: createForm.mode === 'kv' }"
              @click="createForm.mode = 'kv'"
            >
              <strong>kv · 键值模式</strong>
              <span>每个 key 一条记录；并发写入按到达顺序后写覆盖（LWW），旧值仍在历史中。</span>
            </button>
          </div>
        </el-form-item>
        <el-form-item label="schema_version" prop="schema_version">
          <el-input-number v-model="createForm.schema_version" :min="0" :max="999999" />
          <div class="form-hint muted">业务 schema 版本提示，服务端不校验载荷结构。</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="editVisible" title="修改 schema 版本" width="420px">
      <p class="muted dialog-text">
        集合 <code class="inline-code">{{ editName }}</code> 的模式不可修改，只有 schema_version 可以调整。
      </p>
      <el-form label-position="top">
        <el-form-item label="schema_version">
          <el-input-number v-model="editSchemaVersion" :min="0" :max="999999" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="editing" @click="submitEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { Plus, Refresh } from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox, type FormInstance, type FormRules } from 'element-plus'
import { computed, reactive, ref } from 'vue'
import {
  createCollection,
  deleteCollection,
  listCollections,
  updateSchemaVersion,
} from '@/api/collections'
import { errorMessage } from '@/api/http'
import type { CollectionStats, CollectionMode } from '@/api/types'
import { formatBytes, formatDateTime, formatNumber } from '@/utils/format'

const queryClient = useQueryClient()
const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['collections'],
  queryFn: ({ signal }) => listCollections(signal),
})
const collections = computed<CollectionStats[]>(() => data.value?.collections ?? [])

const createVisible = ref(false)
const creating = ref(false)
const createFormRef = ref<FormInstance>()
const createForm = reactive<{ name: string; mode: CollectionMode; schema_version: number }>({
  name: '',
  mode: 'doc',
  schema_version: 1,
})
const createRules: FormRules = {
  name: [
    { required: true, message: '请输入集合名', trigger: 'blur' },
    {
      pattern: /^[a-z0-9][a-z0-9._-]{0,63}$/,
      message: '集合名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$',
      trigger: 'blur',
    },
  ],
}

function openCreate(): void {
  createForm.name = ''
  createForm.mode = 'doc'
  createForm.schema_version = 1
  createVisible.value = true
  createFormRef.value?.clearValidate()
}

async function submitCreate(): Promise<void> {
  const form = createFormRef.value
  if (!form) return
  const valid = await form.validate().catch(() => false)
  if (!valid) return
  creating.value = true
  try {
    await createCollection({ ...createForm })
    ElMessage.success(`集合 ${createForm.name} 已创建`)
    createVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

const editVisible = ref(false)
const editing = ref(false)
const editName = ref('')
const editSchemaVersion = ref(0)

function openEdit(row: CollectionStats): void {
  editName.value = row.name
  editSchemaVersion.value = row.schema_version
  editVisible.value = true
}

async function submitEdit(): Promise<void> {
  editing.value = true
  try {
    await updateSchemaVersion(editName.value, editSchemaVersion.value)
    ElMessage.success('schema_version 已更新')
    editVisible.value = false
    await queryClient.invalidateQueries({ queryKey: ['collections'] })
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    editing.value = false
  }
}

const deletingName = ref<string | null>(null)

async function handleDelete(row: CollectionStats): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除集合“${row.name}”后，该集合内的 ${formatNumber(row.record_count)} 条存活记录、${formatNumber(row.tombstone_count)} 条墓碑记录、全部历史版本和审计记录将被永久删除，无法恢复；客户端白名单中的该集合授权也会被移除。`,
      '删除集合',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingName.value = row.name
  try {
    await deleteCollection(row.name)
    ElMessage.success(`集合 ${row.name} 已删除`)
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['collections'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
      queryClient.invalidateQueries({ queryKey: ['clients'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    deletingName.value = null
  }
}
</script>

<style scoped>
.collections-table :deep(.cell) {
  padding-left: 8px;
  padding-right: 8px;
}

.mode-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  width: 100%;
}

.mode-card {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding: 12px;
  text-align: left;
  border-radius: 10px;
  border: 1px solid var(--dr-border);
  background: var(--dr-surface-2);
  color: var(--dr-text);
  cursor: pointer;
  font-family: inherit;
  font-size: 12.5px;
  line-height: 1.5;
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease,
    background-color 0.15s ease;
}

.mode-card strong {
  font-size: 13.5px;
}

.mode-card span {
  color: var(--dr-text-muted);
}

.mode-card.active {
  border-color: var(--dr-primary);
  background: var(--dr-primary-soft);
  box-shadow: 0 0 0 2px rgba(47, 91, 234, 0.14);
}

.form-hint {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  width: 100%;
}

.dialog-text {
  margin: 0 0 14px;
  line-height: 1.7;
}

.inline-code {
  padding: 1px 6px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 12.5px;
}
</style>
