<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>备份</h1>
        <p>备份通过 SQLite 在线备份 API 生成一致性快照，存放在数据目录的 backups/ 下。</p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
        <el-button type="primary" :loading="creating" @click="handleCreate">
          <el-icon><Plus /></el-icon>
          <span>立即备份</span>
        </el-button>
      </div>
    </div>

    <el-alert type="info" :closable="false" show-icon title="恢复操作需停止服务并通过 CLI 执行">
      <p class="alert-text">
        管理台不支持在线恢复，避免覆盖正在写入的数据。恢复步骤：停止服务后执行下方命令（加 <code>--yes</code> 可跳过确认），
        恢复前当前数据库会自动另存为 <code>pre-restore-*.db</code>。
      </p>
      <div class="command-box">
        <code>python3.12 -B -m dataroost restore &lt;备份文件路径&gt;</code>
        <el-button size="small" text @click="copyRestoreCommand">
          {{ copied ? '已复制' : '复制' }}
        </el-button>
      </div>
    </el-alert>

    <div class="panel">
      <div class="panel-header">
        <h2>备份文件</h2>
        <span class="muted retention-hint">常规备份按保留份数自动清理；迁移前/恢复前安全副本不会被自动清理</span>
      </div>
      <div v-if="error" class="empty-block">
        <p>加载备份失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>
      <el-table v-else v-loading="isLoading" :data="backups" style="width: 100%">
        <el-table-column label="文件名" min-width="280">
          <template #default="{ row }">
            <span class="mono backup-name">{{ row.filename }}</span>
          </template>
        </el-table-column>
        <el-table-column label="类型" min-width="100">
          <template #default="{ row }">
            <el-tag :type="kindTagType(row.kind)" size="small" effect="light">{{ kindLabel(row.kind) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="大小" min-width="96" align="right">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatBytes(row.size) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="创建时间" min-width="180">
          <template #default="{ row }">
            <span class="cell-nowrap">{{ formatDateTime(row.created_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100" fixed="right">
          <template #default="{ row }">
            <el-link
              type="primary"
              :href="backupDownloadUrl(row.filename)"
              :underline="false"
              class="download-link"
            >
              <el-icon><Download /></el-icon>
              <span>下载</span>
            </el-link>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty-block">
            <p>还没有备份。点击「立即备份」创建第一份备份；服务也会每 24 小时自动检查并补做。</p>
            <el-button type="primary" @click="handleCreate">立即备份</el-button>
          </div>
        </template>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { Download, Plus, Refresh } from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage } from 'element-plus'
import { computed, ref } from 'vue'
import { backupDownloadUrl, createBackup, listBackups } from '@/api/backups'
import { errorMessage } from '@/api/http'
import type { BackupInfo } from '@/api/types'
import { copyText } from '@/utils/clipboard'
import { formatBytes, formatDateTime } from '@/utils/format'

const queryClient = useQueryClient()
const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['backups'],
  queryFn: ({ signal }) => listBackups(signal),
})
const backups = computed<BackupInfo[]>(() => data.value?.backups ?? [])

const creating = ref(false)
const copied = ref(false)

function kindLabel(kind: BackupInfo['kind']): string {
  if (kind === 'dataroost') return '常规备份'
  if (kind === 'pre-migrate') return '迁移前'
  return '恢复前'
}

function kindTagType(kind: BackupInfo['kind']): 'primary' | 'warning' | 'info' {
  if (kind === 'dataroost') return 'primary'
  if (kind === 'pre-migrate') return 'warning'
  return 'info'
}

async function handleCreate(): Promise<void> {
  creating.value = true
  try {
    const result = await createBackup()
    ElMessage.success(`备份已创建：${result.backup.filename}`)
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['backups'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (err) {
    ElMessage.error(errorMessage(err))
  } finally {
    creating.value = false
  }
}

async function copyRestoreCommand(): Promise<void> {
  const ok = await copyText('python3.12 -B -m dataroost restore <备份文件路径>')
  copied.value = ok
  if (ok) {
    ElMessage.success('已复制恢复命令')
    window.setTimeout(() => (copied.value = false), 1600)
  } else {
    ElMessage.warning('复制失败，请手动选择命令文本')
  }
}
</script>

<style scoped>
.alert-text {
  margin: 2px 0 10px;
  line-height: 1.65;
}

.alert-text code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 12px;
}

.command-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  border-radius: 8px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-size: 12.5px;
  overflow-x: auto;
}

.retention-hint {
  font-size: 12.5px;
}

.backup-name {
  font-size: 12.5px;
  word-break: break-all;
}

.download-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-weight: 500;
}
</style>
