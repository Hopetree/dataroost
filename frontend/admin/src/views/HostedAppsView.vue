<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>托管应用</h1>
        <p>
          数据目录 <code>apps/</code> 下的单 HTML 应用会自动出现在这里，点击即可在新标签页打开。
        </p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
      </div>
    </div>

    <div class="panel">
      <div class="panel-header apps-header">
        <div class="apps-title">
          <h2>已托管应用</h2>
          <span class="muted">{{ countLabel }}</span>
        </div>
        <el-input
          v-model="query"
          class="search-input"
          placeholder="搜索名称、标题或描述"
          clearable
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
      </div>

      <div v-if="error" class="empty-block">
        <p>加载托管应用失败：{{ errorMessage(error) }}</p>
        <el-button type="primary" size="small" @click="() => refetch()">重试</el-button>
      </div>
      <div v-else-if="isLoading" class="app-grid">
        <div v-for="index in 4" :key="index" class="app-card app-card--skeleton">
          <el-skeleton animated :rows="3" />
        </div>
      </div>
      <div v-else-if="apps.length === 0" class="empty-block">
        <p>
          还没有托管应用。把单 HTML 页面放到数据目录的 <code>apps/&lt;name&gt;/index.html</code>
          后刷新即可自动出现。
        </p>
        <p class="muted empty-hint">
          目录名需匹配 <code>^[a-z0-9][a-z0-9._-]{0,63}$</code>；默认数据目录为
          <code>~/.local/share/dataroost/apps/</code>。
        </p>
      </div>
      <div v-else-if="filteredApps.length === 0" class="empty-block">
        <p>没有匹配「{{ query }}」的托管应用。</p>
        <el-button size="small" @click="query = ''">清空搜索</el-button>
      </div>
      <div v-else class="app-grid">
        <article
          v-for="app in filteredApps"
          :key="app.name"
          class="app-card"
          :data-app-name="app.name"
        >
          <div class="app-card-head">
            <span class="app-avatar" aria-hidden="true">{{ appInitial(app) }}</span>
            <div class="app-heading">
              <h3 class="app-title" :title="app.title">{{ app.title }}</h3>
              <span class="app-name mono">{{ app.url }}</span>
            </div>
          </div>
          <p class="app-desc" :class="{ muted: !app.description }">
            {{ app.description || '暂无描述' }}
          </p>
          <div class="app-card-foot">
            <span class="app-updated muted">更新于 {{ formatDateTime(app.updated_at) }}</span>
            <div class="app-actions">
              <a class="app-open-btn" :href="app.url" target="_blank" rel="noopener noreferrer">
                <el-icon><TopRight /></el-icon>
                <span>打开</span>
              </a>
              <el-button size="small" @click="handleCopy(app)">
                <el-icon><CopyDocument /></el-icon>
                <span>复制链接</span>
              </el-button>
            </div>
          </div>
        </article>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { CopyDocument, Refresh, Search, TopRight } from '@element-plus/icons-vue'
import { useQuery } from '@tanstack/vue-query'
import { ElMessage } from 'element-plus'
import { computed, ref } from 'vue'
import { listHostedApps } from '@/api/apps'
import { errorMessage } from '@/api/http'
import type { HostedAppInfo } from '@/api/types'
import { copyText } from '@/utils/clipboard'
import { formatDateTime } from '@/utils/format'

const query = ref('')
const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['hostedApps'],
  queryFn: ({ signal }) => listHostedApps(signal),
})
const apps = computed<HostedAppInfo[]>(() => data.value?.apps ?? [])
const filteredApps = computed<HostedAppInfo[]>(() => {
  const keyword = query.value.trim().toLowerCase()
  if (!keyword) return apps.value
  return apps.value.filter((app) =>
    [app.name, app.title, app.description].some((value) => value.toLowerCase().includes(keyword)),
  )
})
const countLabel = computed(() => {
  const total = apps.value.length
  if (!query.value.trim()) return `共 ${total} 个`
  return `匹配 ${filteredApps.value.length} / ${total} 个`
})

function appInitial(app: HostedAppInfo): string {
  const source = app.title.trim() || app.name
  return source.slice(0, 1).toUpperCase()
}

async function handleCopy(app: HostedAppInfo): Promise<void> {
  const url = new URL(app.url, window.location.origin).toString()
  const ok = await copyText(url)
  if (ok) {
    ElMessage.success(`已复制 ${url}`)
  } else {
    ElMessage.warning('复制失败，请手动复制地址')
  }
}
</script>

<style scoped>
.page-heading code,
.empty-block code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 12px;
}

.apps-header {
  flex-wrap: wrap;
}

.apps-title {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.search-input {
  width: 250px;
  max-width: 100%;
}

.empty-hint {
  margin: 8px 0 0;
  font-size: 12px;
}

.app-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  padding: 18px 20px;
}

.app-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 16px;
  border: 1px solid var(--dr-border);
  border-radius: 11px;
  background: var(--dr-surface-2);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}

.app-card:hover {
  border-color: var(--dr-border-strong);
  box-shadow: var(--dr-shadow-sm);
}

.app-card--skeleton {
  background: var(--dr-surface);
}

.app-card-head {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}

.app-avatar {
  display: grid;
  place-items: center;
  flex: none;
  width: 38px;
  height: 38px;
  border-radius: 10px;
  background: linear-gradient(150deg, #1b3560, #081426);
  border: 1px solid rgba(148, 163, 184, 0.22);
  color: #f3f7fd;
  font-size: 16px;
  font-weight: 700;
}

.app-heading {
  min-width: 0;
}

.app-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.app-name {
  display: block;
  margin-top: 2px;
  color: var(--dr-text-muted);
  font-size: 11.5px;
  word-break: break-all;
}

.app-desc {
  margin: 0;
  min-height: 41px;
  color: var(--dr-text-secondary);
  font-size: 12.5px;
  line-height: 1.65;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.app-card-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: auto;
}

.app-updated {
  font-size: 11.5px;
}

.app-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.app-actions :deep(.el-button) {
  height: 28px;
  padding: 0 10px;
  font-size: 12px;
}

.app-open-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 11px;
  border-radius: 7px;
  background: var(--dr-primary);
  color: #ffffff;
  font-size: 12px;
  font-weight: 500;
  transition: filter 0.15s ease;
}

.app-open-btn:hover {
  filter: brightness(0.93);
}

@media (max-width: 900px) {
  .app-grid {
    grid-template-columns: 1fr;
  }
}
</style>
