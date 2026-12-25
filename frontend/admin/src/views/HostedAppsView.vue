<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>托管应用</h1>
        <p>
          数据目录 <code>apps/</code> 下的单 HTML 应用会自动出现在这里；可在应用目录放置
          <code>app.json</code> 定义分类、标签、图标等展示元数据。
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
          placeholder="搜索名称、标题、描述、分类或标签"
          clearable
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
      </div>

      <div v-if="!error && !isLoading && apps.length > 0" class="filter-bar">
        <div class="filter-row">
          <span class="filter-label">分类</span>
          <div class="filter-chips">
            <button
              type="button"
              class="filter-pill"
              :class="{ active: activeCategory === null }"
              @click="activeCategory = null"
            >
              全部 <span class="pill-count">{{ apps.length }}</span>
            </button>
            <button
              v-for="option in categories"
              :key="option.label"
              type="button"
              class="filter-pill"
              :class="{ active: activeCategory === option.value }"
              @click="activeCategory = option.value"
            >
              {{ option.label }} <span class="pill-count">{{ option.count }}</span>
            </button>
          </div>
          <button v-if="hasFilters" type="button" class="clear-filter" @click="resetFilters">
            清空筛选
          </button>
        </div>
        <div v-if="tags.length > 0" class="filter-row">
          <span class="filter-label">标签</span>
          <div class="filter-chips">
            <button
              v-for="tag in tags"
              :key="tag.name"
              type="button"
              class="filter-pill"
              :class="{ active: activeTag === tag.name }"
              @click="toggleTag(tag.name)"
            >
              #{{ tag.name }} <span class="pill-count">{{ tag.count }}</span>
            </button>
          </div>
        </div>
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
          <code>~/.local/share/dataroost/apps/</code>。可选放置 <code>app.json</code>
          定义标题、描述、分类、标签、图标、强调色与排序。
        </p>
      </div>
      <div v-else-if="filteredApps.length === 0" class="empty-block">
        <p>没有符合条件的托管应用。</p>
        <el-button size="small" @click="resetFilters">清空筛选</el-button>
      </div>
      <div v-else class="app-grid">
        <article
          v-for="app in filteredApps"
          :key="app.name"
          class="app-card"
          :class="{ 'app-card--featured': app.featured }"
          :style="cardStyle(app)"
          :data-app-name="app.name"
        >
          <div class="app-card-head">
            <span class="app-avatar" aria-hidden="true">
              {{ app.icon || hostedAppInitial(app) }}
            </span>
            <div class="app-heading">
              <div class="app-title-row">
                <h3 class="app-title" :title="app.title">{{ app.title }}</h3>
                <span v-if="app.featured" class="featured-mark" title="精选应用">★</span>
                <span v-if="app.badge" class="app-badge">{{ app.badge }}</span>
              </div>
              <span class="app-name mono">{{ app.url }}</span>
            </div>
          </div>
          <div
            v-if="app.metadata_error"
            class="metadata-warning"
            :title="app.metadata_error"
          >
            <el-icon><WarningFilled /></el-icon>
            <span>app.json 元数据有误，已回退或忽略部分字段</span>
          </div>
          <p class="app-desc" :class="{ muted: !app.description }">
            {{ app.description || '暂无描述' }}
          </p>
          <div v-if="app.category || app.tags.length > 0" class="app-taxonomy">
            <button
              v-if="app.category"
              type="button"
              class="taxonomy-chip category-chip"
              :class="{ active: activeCategory === app.category }"
              @click="toggleCategory(app.category)"
            >
              {{ app.category }}
            </button>
            <button
              v-for="tag in app.tags"
              :key="tag"
              type="button"
              class="taxonomy-chip"
              :class="{ active: activeTag === tag }"
              @click="toggleTag(tag)"
            >
              #{{ tag }}
            </button>
          </div>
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
import { CopyDocument, Refresh, Search, TopRight, WarningFilled } from '@element-plus/icons-vue'
import { useQuery } from '@tanstack/vue-query'
import { ElMessage } from 'element-plus'
import { computed, ref } from 'vue'
import { listHostedApps } from '@/api/apps'
import { errorMessage } from '@/api/http'
import type { HostedAppInfo } from '@/api/types'
import { copyText } from '@/utils/clipboard'
import { formatDateTime } from '@/utils/format'
import { hostedAppAccent, hostedAppInitial } from '@/utils/hostedApps'

interface CategoryOption {
  value: string
  label: string
  count: number
}

interface TagOption {
  name: string
  count: number
}

const query = ref('')
const activeCategory = ref<string | null>(null)
const activeTag = ref<string | null>(null)

const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['hostedApps'],
  queryFn: ({ signal }) => listHostedApps(signal),
})
const apps = computed<HostedAppInfo[]>(() => data.value?.apps ?? [])

const categories = computed<CategoryOption[]>(() => {
  const counts = new Map<string, number>()
  for (const app of apps.value) {
    const key = app.category || ''
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  const options: CategoryOption[] = []
  for (const [value, count] of counts) {
    if (value) options.push({ value, label: value, count })
  }
  options.sort((a, b) => b.count - a.count || a.label.localeCompare(b.label, 'zh-CN'))
  const uncategorized = counts.get('') ?? 0
  if (uncategorized > 0) {
    options.push({ value: '', label: '未分类', count: uncategorized })
  }
  return options
})

const tags = computed<TagOption[]>(() => {
  const counts = new Map<string, number>()
  for (const app of apps.value) {
    for (const tag of app.tags) {
      counts.set(tag, (counts.get(tag) ?? 0) + 1)
    }
  }
  return Array.from(counts.entries())
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'zh-CN'))
})

const hasFilters = computed(
  () => Boolean(query.value.trim()) || activeCategory.value !== null || activeTag.value !== null,
)

const filteredApps = computed<HostedAppInfo[]>(() => {
  const keyword = query.value.trim().toLowerCase()
  return apps.value.filter((app) => {
    if (activeCategory.value !== null && (app.category || '') !== activeCategory.value) {
      return false
    }
    if (activeTag.value !== null && !app.tags.includes(activeTag.value)) {
      return false
    }
    if (!keyword) return true
    const haystack = [
      app.name,
      app.title,
      app.description,
      app.category,
      app.badge,
      ...app.tags,
    ]
      .join('\n')
      .toLowerCase()
    return haystack.includes(keyword)
  })
})

const countLabel = computed(() => {
  const total = apps.value.length
  if (!hasFilters.value) return `共 ${total} 个`
  return `筛选出 ${filteredApps.value.length} / ${total} 个`
})

function cardStyle(app: HostedAppInfo): Record<string, string> {
  return { '--app-accent': hostedAppAccent(app) }
}

function toggleCategory(category: string): void {
  activeCategory.value = activeCategory.value === category ? null : category
}

function toggleTag(tag: string): void {
  activeTag.value = activeTag.value === tag ? null : tag
}

function resetFilters(): void {
  query.value = ''
  activeCategory.value = null
  activeTag.value = null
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
  width: 280px;
  max-width: 100%;
}

.filter-bar {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 12px 20px;
  border-bottom: 1px solid var(--dr-border);
  background: var(--dr-surface-2);
}

.filter-row {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  flex-wrap: wrap;
}

.filter-label {
  flex: none;
  padding-top: 4px;
  color: var(--dr-text-muted);
  font-size: 12px;
  font-weight: 500;
}

.filter-chips {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  gap: 6px;
  min-width: 0;
}

.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--dr-border);
  border-radius: 999px;
  background: var(--dr-surface);
  color: var(--dr-text-secondary);
  cursor: pointer;
  font-family: inherit;
  font-size: 12px;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    color 0.15s ease;
}

.filter-pill:hover {
  border-color: var(--dr-primary);
  color: var(--dr-primary);
}

.filter-pill.active {
  border-color: var(--dr-primary);
  background: var(--dr-primary);
  color: #ffffff;
}

.pill-count {
  font-size: 10.5px;
  opacity: 0.68;
}

.clear-filter {
  flex: none;
  padding: 3px 4px;
  border: none;
  background: none;
  color: var(--dr-primary);
  cursor: pointer;
  font-family: inherit;
  font-size: 12px;
}

.clear-filter:hover {
  text-decoration: underline;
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
  --app-accent: var(--dr-primary);
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 15px 16px;
  border: 1px solid var(--dr-border);
  border-top: 3px solid var(--app-accent);
  border-radius: 11px;
  background: var(--dr-surface-2);
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}

.app-card:hover {
  border-color: var(--dr-border-strong);
  border-top-color: var(--app-accent);
  box-shadow: var(--dr-shadow-sm);
}

.app-card--skeleton {
  border-top-color: var(--dr-border);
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
  width: 40px;
  height: 40px;
  border-radius: 11px;
  background: linear-gradient(
    150deg,
    color-mix(in srgb, var(--app-accent) 86%, #ffffff),
    var(--app-accent)
  );
  color: #ffffff;
  font-size: 17px;
  font-weight: 700;
  line-height: 1;
  box-shadow: 0 7px 16px -10px var(--app-accent);
}

.app-heading {
  min-width: 0;
  flex: 1;
}

.app-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.app-title {
  margin: 0;
  min-width: 0;
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.featured-mark {
  flex: none;
  color: #d97706;
  font-size: 13px;
  line-height: 1;
}

.app-badge {
  flex: none;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 18px;
  white-space: nowrap;
}

.app-name {
  display: block;
  margin-top: 2px;
  color: var(--dr-text-muted);
  font-size: 11.5px;
  word-break: break-all;
}

.metadata-warning {
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 4px 8px;
  border-radius: 7px;
  background: rgba(217, 119, 6, 0.09);
  color: #b45309;
  font-size: 11.5px;
  line-height: 1.4;
  cursor: help;
}

.metadata-warning .el-icon {
  flex: none;
  font-size: 13px;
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

.app-taxonomy {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}

.taxonomy-chip {
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--dr-surface-3);
  color: var(--dr-text-secondary);
  cursor: pointer;
  font-family: inherit;
  font-size: 11px;
  line-height: 18px;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    color 0.15s ease;
}

.taxonomy-chip:hover {
  border-color: var(--dr-primary);
  color: var(--dr-primary);
}

.taxonomy-chip.active {
  border-color: var(--dr-primary);
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
}

.category-chip {
  background: color-mix(in srgb, var(--app-accent) 12%, var(--dr-surface));
  color: color-mix(in srgb, var(--app-accent) 72%, var(--dr-text));
  font-weight: 600;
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
