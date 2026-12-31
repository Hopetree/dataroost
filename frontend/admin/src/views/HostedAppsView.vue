<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>托管应用</h1>
        <p>
          数据目录 <code>apps/</code> 下的单 HTML 应用会自动出现在这里；可以点击「创建应用」上传单页面
          HTML 或合规 ZIP 包，也可以在已有应用卡片上点击「更新应用」重新上传新版本包，并通过
          <code>app.json</code> 或「编辑元数据」维护展示信息。托管应用运行在独立端口/来源，
          不会共享管理台登录态；仍建议只上传或放置可信自有页面。
        </p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
        <el-button type="primary" @click="openCreateApp">
          <el-icon><Plus /></el-icon>
          <span>创建应用</span>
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
          还没有托管应用。点击「创建应用」上传单页面 HTML 或 ZIP 包，或把单 HTML 页面放到数据目录的
          <code>apps/&lt;name&gt;/index.html</code> 后刷新。
        </p>
        <p class="muted empty-hint">
          目录名需匹配 <code>^[a-z0-9][a-z0-9._-]{0,63}$</code>；默认数据目录为
          <code>~/.local/share/dataroost/apps/</code>。可选放置 <code>app.json</code>
          定义标题、描述、分类、标签、图标、强调色与排序。
        </p>
        <el-button type="primary" style="margin-top: 12px" @click="openCreateApp">
          <el-icon><Plus /></el-icon>
          <span>创建应用</span>
        </el-button>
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
                <span v-if="app.badge" class="app-badge" :title="app.badge">{{ app.badge }}</span>
                <span
                  v-if="app.metadata_error"
                  class="metadata-warning-icon"
                  :title="app.metadata_error"
                  aria-label="app.json 元数据有误，已回退或忽略部分字段"
                >
                  <el-icon><WarningFilled /></el-icon>
                </span>
              </div>
              <span class="app-name mono" :title="app.url">{{ app.url }}</span>
            </div>
          </div>
          <p class="app-desc" :class="{ muted: !app.description }">
            {{ app.description || '暂无描述' }}
          </p>
          <div class="app-taxonomy">
            <span v-if="!app.category && app.tags.length === 0" class="taxonomy-empty">
              未分类
            </span>
            <button
              v-if="app.category"
              type="button"
              class="taxonomy-chip category-chip"
              :class="{ active: activeCategory === app.category }"
              :title="app.category"
              @click="toggleCategory(app.category)"
            >
              {{ app.category }}
            </button>
            <button
              v-for="tag in visibleTags(app)"
              :key="tag"
              type="button"
              class="taxonomy-chip"
              :class="{ active: activeTag === tag }"
              :title="`#${tag}`"
              @click="toggleTag(tag)"
            >
              #{{ tag }}
            </button>
            <span
              v-if="hiddenTags(app).length > 0"
              class="taxonomy-chip taxonomy-more"
              :title="hiddenTagsTitle(app)"
            >
              +{{ hiddenTags(app).length }}
            </span>
          </div>
          <div class="app-card-foot">
            <span class="app-updated muted" :title="formatDateTime(app.updated_at)">
              更新于 {{ formatDateTime(app.updated_at) }}
            </span>
            <div class="app-actions">
              <a class="app-open-btn" :href="hostedAppHref(app)" target="_blank" rel="noopener noreferrer">
                <el-icon><TopRight /></el-icon>
                <span>打开</span>
              </a>
              <el-button size="small" @click="openUpdateApp(app)">
                <el-icon><Upload /></el-icon>
                <span>更新应用</span>
              </el-button>
              <el-button size="small" @click="openEditor(app)">
                <el-icon><EditPen /></el-icon>
                <span>编辑元数据</span>
              </el-button>
              <el-button size="small" @click="handleCopy(app)">
                <el-icon><CopyDocument /></el-icon>
                <span>复制链接</span>
              </el-button>
              <el-button size="small" @click="openRenameApp(app)">
                <el-icon><Edit /></el-icon>
                <span>重命名</span>
              </el-button>
              <el-button
                size="small"
                type="danger"
                plain
                :loading="deletingName === app.name"
                @click="handleDeleteApp(app)"
              >
                <el-icon><Delete /></el-icon>
                <span>删除</span>
              </el-button>
            </div>
          </div>
        </article>
      </div>
    </div>

    <el-dialog
      v-model="editorVisible"
      :title="`编辑元数据${editingApp ? ` · ${editingApp.title}` : ''}`"
      width="min(920px, 94vw)"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <div class="meta-dialog-intro muted">
        修改 <code>apps/{{ editingApp?.name }}/app.json</code>，右侧实时预览 JSON；点击「保存元数据」后立即写入并刷新列表。
      </div>
      <div class="meta-dialog-body">
        <div class="meta-form">
          <div class="meta-field">
            <label for="meta-title">
              标题 <span class="field-key">title</span>
            </label>
            <el-input
              id="meta-title"
              v-model="metaForm.title"
              maxlength="120"
              show-word-limit
              placeholder="例如 江南百景图 · 江南人物志"
            />
          </div>
          <div class="meta-field">
            <label for="meta-description">
              描述 <span class="field-key">description</span>
            </label>
            <el-input
              id="meta-description"
              v-model="metaForm.description"
              type="textarea"
              :rows="3"
              maxlength="400"
              show-word-limit
              placeholder="应用描述，建议 1–2 句话"
            />
          </div>
          <div class="meta-grid">
            <div class="meta-field">
              <label for="meta-category">
                分类 <span class="field-key">category</span>
              </label>
              <el-input
                id="meta-category"
                v-model="metaForm.category"
                maxlength="32"
                placeholder="例如 游戏 / 工具 / 数据"
              />
            </div>
            <div class="meta-field">
              <label for="meta-badge">
                徽标 <span class="field-key">badge</span>
              </label>
              <el-input
                id="meta-badge"
                v-model="metaForm.badge"
                maxlength="16"
                placeholder="例如 NEW / 示例"
              />
            </div>
          </div>
          <div class="meta-field">
            <label for="meta-tags">
              标签 <span class="field-key">tags</span>
            </label>
            <el-input
              id="meta-tags"
              v-model="metaForm.tagsText"
              placeholder="用逗号分隔，例如：待办, 离线同步, 工具"
            />
            <div v-if="parsedTags.length > 0" class="tag-preview">
              <span v-for="tag in parsedTags" :key="tag" class="tag-preview-chip">#{{ tag }}</span>
            </div>
            <div v-if="tagError" class="field-error">{{ tagError }}</div>
          </div>
          <div class="meta-grid">
            <div class="meta-field">
              <label for="meta-icon">
                图标 <span class="field-key">icon</span>
              </label>
              <el-input
                id="meta-icon"
                v-model="metaForm.icon"
                maxlength="16"
                placeholder="例如 🏯 或单个字符"
              />
            </div>
            <div class="meta-field">
              <label>
                强调色 <span class="field-key">accent</span>
              </label>
              <div class="accent-row">
                <el-color-picker
                  v-model="accentPickerValue"
                  class="accent-color-picker"
                  :class="{ 'is-auto': !metaForm.accent }"
                  popper-class="hosted-accent-picker"
                  :predefine="HOSTED_APP_ACCENT_PALETTE"
                  color-format="hex"
                  aria-label="强调色"
                />
                <span class="accent-value mono" :class="{ 'is-auto': !metaForm.accent }">
                  {{ metaForm.accent || '自动配色' }}
                </span>
                <el-button v-if="metaForm.accent" size="small" text @click="metaForm.accent = ''">
                  恢复自动
                </el-button>
              </div>
              <div v-if="accentError" class="field-error">{{ accentError }}</div>
            </div>
          </div>
          <div class="meta-grid">
            <div class="meta-field">
              <label for="meta-order">
                排序权重 <span class="field-key">order</span>
              </label>
              <el-input-number
                id="meta-order"
                v-model="metaForm.order"
                :min="-100000"
                :max="100000"
                :step="10"
                controls-position="right"
              />
              <div class="field-hint muted">数值越小越靠前，默认 1000（默认值不会写入 JSON）</div>
            </div>
            <div class="meta-field">
              <label>
                精选 <span class="field-key">featured</span>
              </label>
              <div class="switch-row">
                <el-switch v-model="metaForm.featured" aria-label="精选应用" />
                <span class="muted">开启后列表优先展示并显示 ★</span>
              </div>
            </div>
          </div>
        </div>

        <div class="meta-preview">
          <div class="preview-header">
            <span>JSON 预览</span>
            <span class="mono muted">app.json</span>
          </div>
          <pre class="preview-code">{{ previewJson }}</pre>
          <p class="muted preview-hint">
            空字段与默认值不会写入文件；点击「保存元数据」后立即写入该应用的 <code>app.json</code>。
          </p>
        </div>
      </div>
      <template #footer>
        <el-button @click="editorVisible = false">取消</el-button>
        <el-button :disabled="saving" @click="resetMetaForm">重置</el-button>
        <el-button type="primary" :loading="saving" @click="saveMetadata">
          <el-icon><Check /></el-icon>
          <span>保存元数据</span>
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="createVisible"
      title="创建应用"
      width="580px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <p class="upload-intro muted">
        上传后会创建应用目录 <code>apps/&lt;name&gt;/</code> 并立即出现在托管应用列表中。
      </p>
      <el-form label-position="top" @submit.prevent="submitCreateApp">
        <el-form-item label="应用目录名" required>
          <el-input
            id="create-app-name"
            v-model="createForm.name"
            placeholder="例如 myapp 或 todo"
            maxlength="64"
            show-word-limit
          />
          <div class="field-hint muted">
            仅小写字母、数字、点、下划线和连字符，以字母或数字开头，1-64 个字符；不能与已有应用重名。
          </div>
        </el-form-item>
        <el-form-item label="应用文件" required>
          <input
            id="create-app-file"
            ref="createFileInput"
            class="app-file-input"
            type="file"
            accept=".html,.htm,.zip"
            @change="onCreateFileChange"
          />
          <div v-if="createForm.file" class="file-picked">
            已选择：<span class="mono">{{ createForm.file.name }}</span>
            （{{ formatBytes(createForm.file.size) }}）
          </div>
          <div class="field-hint muted">支持单个 .html / .htm 单页面，或合规的 .zip 应用包。</div>
        </el-form-item>
      </el-form>
      <div class="upload-rules muted">
        <strong>ZIP 合规要求</strong>
        <ul>
          <li>
            根目录或唯一顶层目录下必须包含 UTF-8 编码的 <code>index.html</code>；
          </li>
          <li>
            仅允许常见静态资源扩展名：HTML/CSS/JS/MJS/JSON/Webmanifest/TXT/XML/MAP、SVG/PNG/JPG/JPEG/GIF/WebP/AVIF/ICO/BMP、WOFF/WOFF2/TTF/OTF；
          </li>
          <li>
            禁止路径穿越、绝对路径、反斜杠、隐藏文件/目录、符号链接、加密条目与可执行/服务端脚本；自动忽略
            <code>__MACOSX</code>、<code>.DS_Store</code> 与 <code>Thumbs.db</code>；
          </li>
          <li>
            最多 1000 个文件，单个文件 ≤ 64 MiB，解压后总大小 ≤ 128 MiB；上传体积同时受
            <code>limits.max_app_upload_bytes</code> 限制（默认 50 MiB）；
          </li>
          <li>如包含 <code>app.json</code>，其内容必须符合应用元数据格式。</li>
        </ul>
      </div>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submitCreateApp">
          <el-icon><Plus /></el-icon>
          <span>创建应用</span>
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="updateVisible"
      :title="updateTarget ? `更新应用 · ${updateTarget.name}` : '更新应用'"
      width="580px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <p class="upload-intro muted">
        上传新的单页面 HTML 或合规 ZIP 包将整体替换
        <code>apps/{{ updateTarget?.name }}/</code> 中的现有文件（旧包中不在新包里的文件会被移除）。
      </p>
      <el-form label-position="top" @submit.prevent="submitUpdateApp">
        <el-form-item label="应用文件" required>
          <input
            id="update-app-file"
            ref="updateFileInput"
            class="app-file-input"
            type="file"
            accept=".html,.htm,.zip"
            @change="onUpdateFileChange"
          />
          <div v-if="updateForm.file" class="file-picked">
            已选择：<span class="mono">{{ updateForm.file.name }}</span>
            （{{ formatBytes(updateForm.file.size) }}）
          </div>
          <div class="field-hint muted">
            支持单个 .html / .htm 单页面，或合规的 .zip 应用包；校验规则与创建应用一致。
          </div>
        </el-form-item>
        <el-form-item label="元数据">
          <el-checkbox v-model="updateForm.overwriteMetadata">覆盖现有元数据</el-checkbox>
          <div class="field-hint muted">
            不勾选：保留现有 <code>app.json</code> 元数据；如果当前没有 app.json，则使用上传包中的
            app.json 或页面 HTML 元数据。<br />
            勾选：使用上传包中的 <code>app.json</code> 覆盖现有元数据；如果上传包不含 app.json（例如单
            HTML），将移除现有 app.json 并改用新页面 HTML 元数据。
          </div>
        </el-form-item>
      </el-form>
      <div class="upload-rules muted">
        <strong>ZIP 合规要求</strong>
        <ul>
          <li>
            根目录或唯一顶层目录下必须包含 UTF-8 编码的 <code>index.html</code>；
          </li>
          <li>
            仅允许常见静态资源扩展名：HTML/CSS/JS/MJS/JSON/Webmanifest/TXT/XML/MAP、SVG/PNG/JPG/JPEG/GIF/WebP/AVIF/ICO/BMP、WOFF/WOFF2/TTF/OTF；
          </li>
          <li>
            禁止路径穿越、绝对路径、反斜杠、隐藏文件/目录、符号链接、加密条目与可执行/服务端脚本；自动忽略
            <code>__MACOSX</code>、<code>.DS_Store</code> 与 <code>Thumbs.db</code>；
          </li>
          <li>
            最多 1000 个文件，单个文件 ≤ 64 MiB，解压后总大小 ≤ 128 MiB；上传体积同时受
            <code>limits.max_app_upload_bytes</code> 限制（默认 50 MiB）；
          </li>
          <li>如包含 <code>app.json</code>，其内容必须符合应用元数据格式。</li>
        </ul>
      </div>
      <template #footer>
        <el-button @click="updateVisible = false">取消</el-button>
        <el-button type="primary" :loading="updating" @click="submitUpdateApp">
          <el-icon><Upload /></el-icon>
          <span>更新应用</span>
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="renameVisible"
      :title="renameTarget ? `重命名应用 · ${renameTarget.name}` : '重命名应用'"
      width="480px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <p class="upload-intro muted">
        重命名会修改应用目录名与访问地址，应用文件与 <code>app.json</code> 元数据保持不变。
      </p>
      <el-form label-position="top" @submit.prevent="submitRenameApp">
        <el-form-item label="新应用目录名" required>
          <el-input
            id="rename-app-name"
            v-model="renameForm.newName"
            maxlength="64"
            show-word-limit
            placeholder="例如 my.app"
          />
          <div class="field-hint muted">
            仅小写字母、数字、点、下划线和连字符，以字母或数字开头，1-64 个字符；目标目录不能已存在。
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="renameVisible = false">取消</el-button>
        <el-button type="primary" :loading="renaming" @click="submitRenameApp">
          确认重命名
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import {
  Check,
  CopyDocument,
  Delete,
  Edit,
  EditPen,
  Plus,
  Refresh,
  Search,
  TopRight,
  Upload,
  WarningFilled,
} from '@element-plus/icons-vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ElMessage, ElMessageBox } from 'element-plus'
import { computed, reactive, ref } from 'vue'
import {
  createHostedApp,
  deleteHostedApp,
  listHostedApps,
  renameHostedApp,
  saveHostedAppMetadata,
  updateHostedApp,
} from '@/api/apps'
import { errorMessage } from '@/api/http'
import type { HostedAppInfo, HostedAppMetadata } from '@/api/types'
import { copyText } from '@/utils/clipboard'
import { formatBytes, formatDateTime } from '@/utils/format'
import {
  HOSTED_APP_ACCENT_PALETTE,
  hostedAppAccent,
  hostedAppHref as resolveHostedAppHref,
  hostedAppInitial,
} from '@/utils/hostedApps'

interface CategoryOption {
  value: string
  label: string
  count: number
}

interface TagOption {
  name: string
  count: number
}

const queryClient = useQueryClient()
const query = ref('')
const activeCategory = ref<string | null>(null)
const activeTag = ref<string | null>(null)

const { data, isLoading, isFetching, error, refetch } = useQuery({
  queryKey: ['hostedApps'],
  queryFn: ({ signal }) => listHostedApps(signal),
})
const apps = computed<HostedAppInfo[]>(() => data.value?.apps ?? [])
const appsOrigin = computed<string | null>(() => data.value?.apps_origin ?? null)

function hostedAppHref(app: HostedAppInfo): string {
  return resolveHostedAppHref(app, appsOrigin.value)
}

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

const MAX_VISIBLE_TAGS = 5

function visibleTags(app: HostedAppInfo): string[] {
  return app.tags.slice(0, MAX_VISIBLE_TAGS)
}

function hiddenTags(app: HostedAppInfo): string[] {
  return app.tags.slice(MAX_VISIBLE_TAGS)
}

function hiddenTagsTitle(app: HostedAppInfo): string {
  return hiddenTags(app)
    .map((tag) => `#${tag}`)
    .join(' ')
}

function resetFilters(): void {
  query.value = ''
  activeCategory.value = null
  activeTag.value = null
}

async function handleCopy(app: HostedAppInfo): Promise<void> {
  const url = hostedAppHref(app)
  const ok = await copyText(url)
  if (ok) {
    ElMessage.success(`已复制 ${url}`)
  } else {
    ElMessage.warning('复制失败，请手动复制地址')
  }
}

interface MetaForm {
  title: string
  description: string
  category: string
  badge: string
  tagsText: string
  icon: string
  accent: string
  featured: boolean
  order: number | undefined
}

const DEFAULT_META_FORM: MetaForm = {
  title: '',
  description: '',
  category: '',
  badge: '',
  tagsText: '',
  icon: '',
  accent: '',
  featured: false,
  order: 1000,
}
const ACCENT_RE = /^#[0-9a-fA-F]{6}$/

const editorVisible = ref(false)
const metaForm = reactive<MetaForm>({ ...DEFAULT_META_FORM })
const editingApp = ref<HostedAppInfo | null>(null)
const editingInitial = ref<MetaForm | null>(null)
const saving = ref(false)

function metaFormFromApp(app: HostedAppInfo): MetaForm {
  return {
    title: app.title || '',
    description: app.description || '',
    category: app.category || '',
    badge: app.badge || '',
    tagsText: (app.tags || []).join(', '),
    icon: app.icon || '',
    accent: app.accent || '',
    featured: Boolean(app.featured),
    order: app.order ?? 1000,
  }
}

function applyMetaForm(source: MetaForm): void {
  Object.assign(metaForm, { ...source })
}

function resetMetaForm(): void {
  applyMetaForm(editingInitial.value ?? DEFAULT_META_FORM)
}

function openEditor(app: HostedAppInfo): void {
  editingApp.value = app
  editingInitial.value = metaFormFromApp(app)
  resetMetaForm()
  editorVisible.value = true
}

function normalizeTags(text: string): string[] {
  const result: string[] = []
  const seen = new Set<string>()
  for (const part of text.split(/[,，、\n]/)) {
    const value = part.trim().replace(/\s+/g, ' ')
    if (!value || seen.has(value)) continue
    seen.add(value)
    result.push(value)
  }
  return result
}

const parsedTags = computed(() => normalizeTags(metaForm.tagsText))
const tagError = computed(() => {
  if (parsedTags.value.length > 12) return '最多填写 12 个标签'
  const tooLong = parsedTags.value.find((tag) => tag.length > 24)
  return tooLong ? `标签「${tooLong}」不能超过 24 个字符` : ''
})
const accentError = computed(() => {
  const value = metaForm.accent.trim()
  return value && !ACCENT_RE.test(value) ? '强调色必须是 #RRGGBB 格式' : ''
})

function normalizeAccentInput(value: string): string {
  const trimmed = value.trim()
  if (/^#[0-9a-fA-F]{6}$/.test(trimmed)) return trimmed.toLowerCase()
  const short = /^#([0-9a-fA-F])([0-9a-fA-F])([0-9a-fA-F])$/.exec(trimmed)
  if (short) {
    return `#${short[1]}${short[1]}${short[2]}${short[2]}${short[3]}${short[3]}`.toLowerCase()
  }
  return trimmed
}

const accentPickerValue = computed<string | null>({
  get: () => metaForm.accent || null,
  set: (value) => {
    metaForm.accent = value ? normalizeAccentInput(String(value)) : ''
  },
})
const metadataObject = computed<HostedAppMetadata>(() => {
  const obj: HostedAppMetadata = {}
  const title = metaForm.title.trim()
  if (title) obj.title = title
  const description = metaForm.description.trim()
  if (description) obj.description = description
  const category = metaForm.category.trim()
  if (category) obj.category = category
  if (parsedTags.value.length > 0) obj.tags = parsedTags.value
  const icon = metaForm.icon.trim()
  if (icon) obj.icon = icon
  const accent = metaForm.accent.trim()
  if (accent && !accentError.value) obj.accent = accent.toLowerCase()
  const badge = metaForm.badge.trim()
  if (badge) obj.badge = badge
  if (metaForm.featured) obj.featured = true
  const order = Number(metaForm.order)
  if (Number.isFinite(order) && order !== 1000) {
    obj.order = Number.isInteger(order) ? order : Number(order.toFixed(4))
  }
  return obj
})
const previewJson = computed(() => JSON.stringify(metadataObject.value, null, 2))

function validateMetadataForm(): boolean {
  if (accentError.value) {
    ElMessage.warning(accentError.value)
    return false
  }
  if (tagError.value) {
    ElMessage.warning(tagError.value)
    return false
  }
  if (!Number.isFinite(Number(metaForm.order))) {
    ElMessage.warning('排序权重必须是数字')
    return false
  }
  if (Object.keys(metadataObject.value).length === 0) {
    ElMessage.warning('请至少填写一项元数据')
    return false
  }
  return true
}

const createVisible = ref(false)
const creating = ref(false)
const createFileInput = ref<HTMLInputElement | null>(null)
const createForm = reactive<{ name: string; file: File | null }>({ name: '', file: null })
const APP_NAME_RE = /^[a-z0-9][a-z0-9._-]{0,63}$/

function openCreateApp(): void {
  createForm.name = ''
  createForm.file = null
  if (createFileInput.value) createFileInput.value.value = ''
  createVisible.value = true
}

function onCreateFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  createForm.file = input.files?.[0] ?? null
}

async function submitCreateApp(): Promise<void> {
  if (creating.value) return
  const name = createForm.name.trim()
  if (!APP_NAME_RE.test(name)) {
    ElMessage.warning('应用目录名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$')
    return
  }
  const file = createForm.file
  if (!file) {
    ElMessage.warning('请选择要上传的 HTML 或 ZIP 文件')
    return
  }
  const lower = file.name.toLowerCase()
  if (!lower.endsWith('.html') && !lower.endsWith('.htm') && !lower.endsWith('.zip')) {
    ElMessage.warning('仅支持 .html / .htm 单页面或 .zip 应用包')
    return
  }
  creating.value = true
  try {
    await createHostedApp({ name, file })
    ElMessage.success(`应用 ${name} 已创建`)
    createVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    creating.value = false
  }
}

const updateVisible = ref(false)
const updating = ref(false)
const updateFileInput = ref<HTMLInputElement | null>(null)
const updateTarget = ref<HostedAppInfo | null>(null)
const updateForm = reactive<{ file: File | null; overwriteMetadata: boolean }>({
  file: null,
  overwriteMetadata: false,
})

function openUpdateApp(app: HostedAppInfo): void {
  updateTarget.value = app
  updateForm.file = null
  updateForm.overwriteMetadata = false
  if (updateFileInput.value) updateFileInput.value.value = ''
  updateVisible.value = true
}

function onUpdateFileChange(event: Event): void {
  const input = event.target as HTMLInputElement
  updateForm.file = input.files?.[0] ?? null
}

async function submitUpdateApp(): Promise<void> {
  if (updating.value) return
  const app = updateTarget.value
  if (!app) return
  const file = updateForm.file
  if (!file) {
    ElMessage.warning('请选择要上传的 HTML 或 ZIP 文件')
    return
  }
  const lower = file.name.toLowerCase()
  if (!lower.endsWith('.html') && !lower.endsWith('.htm') && !lower.endsWith('.zip')) {
    ElMessage.warning('仅支持 .html / .htm 单页面或 .zip 应用包')
    return
  }
  updating.value = true
  try {
    await updateHostedApp({
      name: app.name,
      file,
      overwriteMetadata: updateForm.overwriteMetadata,
    })
    ElMessage.success(`应用 ${app.name} 已更新`)
    updateVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    updating.value = false
  }
}

async function saveMetadata(): Promise<void> {
  if (!editingApp.value || saving.value) return
  if (!validateMetadataForm()) return
  saving.value = true
  const appName = editingApp.value.name
  try {
    await saveHostedAppMetadata(appName, metadataObject.value)
    ElMessage.success(`已保存 ${appName} 的元数据`)
    editorVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    saving.value = false
  }
}

const renameVisible = ref(false)
const renaming = ref(false)
const renameTarget = ref<HostedAppInfo | null>(null)
const renameForm = reactive({ newName: '' })

function openRenameApp(app: HostedAppInfo): void {
  renameTarget.value = app
  renameForm.newName = app.name
  renameVisible.value = true
}

async function submitRenameApp(): Promise<void> {
  if (renaming.value) return
  const app = renameTarget.value
  if (!app) return
  const newName = renameForm.newName.trim()
  if (!APP_NAME_RE.test(newName)) {
    ElMessage.warning('应用目录名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$')
    return
  }
  if (newName === app.name) {
    renameVisible.value = false
    return
  }
  renaming.value = true
  try {
    await renameHostedApp(app.name, newName)
    ElMessage.success(`应用 ${app.name} 已重命名为 ${newName}`)
    renameVisible.value = false
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    renaming.value = false
  }
}

const deletingName = ref<string | null>(null)

async function handleDeleteApp(app: HostedAppInfo): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除应用“${app.title}”（${app.name}）会永久移除 apps/${app.name}/ 目录中的全部文件与元数据，无法恢复；对应的访问地址也会失效。`,
      '删除托管应用',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
  } catch {
    return
  }
  deletingName.value = app.name
  try {
    await deleteHostedApp(app.name)
    ElMessage.success(`应用 ${app.name} 已删除`)
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['hostedApps'] }),
      queryClient.invalidateQueries({ queryKey: ['overview'] }),
    ])
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    deletingName.value = null
  }
}
</script>

<style scoped>
.page-heading code,
.meta-dialog-intro code,
.meta-preview code,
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
  width: 320px;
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

.app-card > * {
  min-width: 0;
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
  height: 40px;
  min-width: 0;
  overflow: hidden;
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
  overflow: hidden;
}

.app-title-row {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 20px;
  min-width: 0;
}

.app-title {
  margin: 0;
  flex: 1 1 auto;
  min-width: 0;
  font-size: 14px;
  font-weight: 600;
  line-height: 20px;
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
  max-width: 84px;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
  font-size: 10.5px;
  font-weight: 600;
  line-height: 18px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.metadata-warning-icon {
  display: inline-grid;
  place-items: center;
  flex: none;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: rgba(217, 119, 6, 0.12);
  color: #b45309;
  font-size: 13px;
  cursor: help;
}

.app-name {
  display: block;
  margin-top: 2px;
  color: var(--dr-text-muted);
  font-size: 11.5px;
  line-height: 18px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.app-desc {
  margin: 0;
  height: calc(1.65em * 2);
  min-height: calc(1.65em * 2);
  color: var(--dr-text-secondary);
  font-size: 12.5px;
  line-height: 1.65;
  overflow-wrap: anywhere;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.app-taxonomy {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  flex-wrap: nowrap;
  overflow: hidden;
}

.taxonomy-chip {
  flex: 0 1 auto;
  min-width: 0;
  max-width: 88px;
  padding: 2px 8px;
  border: 1px solid transparent;
  border-radius: 999px;
  background: var(--dr-surface-3);
  color: var(--dr-text-secondary);
  cursor: pointer;
  font-family: inherit;
  font-size: 11px;
  line-height: 18px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease,
    color 0.15s ease;
}

.taxonomy-chip.taxonomy-more,
.taxonomy-empty {
  flex: none;
  cursor: default;
}

.taxonomy-chip.taxonomy-more {
  max-width: none;
  padding-left: 6px;
  padding-right: 6px;
}

.taxonomy-chip.taxonomy-more:hover {
  border-color: transparent;
  color: var(--dr-text-secondary);
}

.taxonomy-empty {
  display: inline-flex;
  align-items: center;
  height: 24px;
  color: var(--dr-text-muted);
  font-size: 11px;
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
  flex-direction: column;
  gap: 8px;
  margin-top: auto;
  padding-top: 10px;
  border-top: 1px dashed var(--dr-border);
}

.app-updated {
  display: block;
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.app-actions {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
}

.app-actions :deep(.el-button) {
  width: 100%;
  margin-left: 0;
  height: 28px;
  padding: 0 6px;
  font-size: 12px;
}

.app-open-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  height: 28px;
  padding: 0 6px;
  border-radius: 7px;
  background: var(--dr-primary);
  color: #ffffff;
  font-size: 12px;
  font-weight: 500;
  transition: filter 0.15s ease;
  white-space: nowrap;
}

.app-open-btn:hover {
  filter: brightness(0.93);
}

.meta-dialog-intro {
  margin-bottom: 14px;
  line-height: 1.65;
}

.meta-dialog-intro code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 12px;
}

.meta-dialog-body {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr);
  gap: 18px;
  align-items: start;
}

.meta-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

.meta-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.meta-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}

.meta-field > label {
  display: flex;
  align-items: baseline;
  gap: 6px;
  color: var(--dr-text-secondary);
  font-size: 12.5px;
  font-weight: 600;
}

.field-key {
  color: var(--dr-text-muted);
  font-family: var(--dr-mono);
  font-size: 10.5px;
  font-weight: 400;
}

.meta-field :deep(.el-input-number) {
  width: 100%;
}

.tag-preview {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 2px;
}

.tag-preview-chip {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
  font-size: 11px;
  line-height: 18px;
}

.field-error {
  color: var(--dr-danger);
  font-size: 11.5px;
  line-height: 1.45;
}

.field-hint {
  font-size: 11.5px;
  line-height: 1.45;
}

.upload-intro {
  margin: 0 0 14px;
  line-height: 1.7;
}

.app-file-input {
  width: 100%;
  padding: 9px 10px;
  border: 1px dashed var(--dr-border-strong);
  border-radius: 9px;
  background: var(--dr-surface-2);
  color: var(--dr-text-secondary);
  font-family: inherit;
  font-size: 12.5px;
}

.file-picked {
  margin-top: 6px;
  color: var(--dr-text-secondary);
  font-size: 12.5px;
}

.upload-rules {
  margin-top: 6px;
  padding: 10px 12px;
  border: 1px solid var(--dr-border);
  border-radius: 9px;
  background: var(--dr-surface-2);
  font-size: 12px;
  line-height: 1.65;
}

.upload-rules strong {
  color: var(--dr-text-secondary);
}

.upload-rules ul {
  margin: 4px 0 0;
  padding-left: 18px;
}

.upload-rules li {
  margin-bottom: 2px;
}

.upload-rules code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 11.5px;
}

.accent-row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  flex-wrap: wrap;
}

.accent-value {
  color: var(--dr-text-secondary);
  font-size: 11.5px;
}

.accent-value.is-auto {
  color: var(--dr-text-muted);
}

.switch-row {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 34px;
  font-size: 12px;
}

.meta-preview {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
  padding: 12px;
  border: 1px solid var(--dr-border);
  border-radius: 10px;
  background: var(--dr-surface-2);
}

.preview-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--dr-text-secondary);
  font-size: 12.5px;
  font-weight: 600;
}

.preview-code {
  margin: 0;
  min-height: 320px;
  max-height: 430px;
  padding: 12px;
  overflow: auto;
  border-radius: 8px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-family: var(--dr-mono);
  font-size: 11.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}

.preview-hint {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.55;
}

@media (max-width: 1200px) {
  .app-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 760px) {
  .meta-dialog-body,
  .meta-grid {
    grid-template-columns: 1fr;
  }

  .app-actions {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
