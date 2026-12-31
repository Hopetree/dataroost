<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>概览</h1>
        <p>服务运行状态与数据规模一览</p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
        <el-button type="primary" @click="$router.push({ name: 'collections' })">
          <el-icon><Collection /></el-icon>
          <span>管理集合</span>
        </el-button>
      </div>
    </div>

    <div v-if="error" class="panel error-panel">
      <el-result icon="error" title="加载概览失败" :sub-title="errorMessage(error)">
        <template #extra>
          <el-button type="primary" @click="() => refetch()">重试</el-button>
        </template>
      </el-result>
    </div>

    <template v-else>
      <div v-if="!data" class="stat-grid">
        <div v-for="index in 8" :key="index" class="stat-card skeleton-card">
          <el-skeleton animated :rows="2" />
        </div>
      </div>

      <div v-else class="stat-grid">
        <article v-for="card in cards" :key="card.label" class="stat-card">
          <div class="stat-icon" :style="{ background: card.soft, color: card.color }">
            <el-icon :size="20"><component :is="card.icon" /></el-icon>
          </div>
          <div class="stat-main">
            <div class="stat-label">{{ card.label }}</div>
            <div class="stat-value" :title="card.valueTitle ?? card.value">{{ card.value }}</div>
            <div class="stat-sub">{{ card.sub }}</div>
          </div>
        </article>
      </div>

      <div v-if="data" class="overview-grid">
        <section class="panel">
          <div class="panel-header">
            <h2>服务信息</h2>
            <el-tag size="small" type="success" effect="light">运行中</el-tag>
          </div>
          <div class="panel-body">
            <dl class="kv-list">
              <dt>服务版本</dt>
              <dd>
                <span class="mono">v{{ data.version }}</span>
                <span class="muted"> · 同步协议 v{{ data.protocol_version }}</span>
              </dd>
              <dt>实例 ID</dt>
              <dd class="mono">{{ data.instance_id }}</dd>
              <dt>初始化时间</dt>
              <dd>{{ formatDateTime(data.initialized_at) }}</dd>
              <dt>本次启动时间</dt>
              <dd>{{ formatDateTime(data.started_at) }}</dd>
              <dt>数据库文件</dt>
              <dd>
                {{ formatBytes(data.database_file_size_bytes) }}
                <span class="muted">（WAL {{ formatBytes(data.database_wal_size_bytes) }}）</span>
              </dd>
              <dt>清理水位线</dt>
              <dd class="mono">tombstone_watermark = {{ data.tombstone_watermark }}</dd>
            </dl>
          </div>
        </section>

        <section class="panel">
          <div class="panel-header">
            <h2>最近备份</h2>
            <el-button text type="primary" size="small" @click="$router.push({ name: 'backups' })">
              全部备份
              <el-icon><ArrowRight /></el-icon>
            </el-button>
          </div>
          <div class="panel-body">
            <template v-if="data.latest_backup">
              <div class="latest-backup">
                <div class="backup-file mono">{{ data.latest_backup.filename }}</div>
                <div class="backup-meta muted">
                  {{ formatBytes(data.latest_backup.size) }} · {{ formatDateTime(data.latest_backup.created_at) }}
                </div>
              </div>
              <p class="muted backup-count">共保留 {{ data.backups_count }} 份备份（含迁移前/恢复前安全副本）</p>
            </template>
            <div v-else class="empty-block compact">
              还没有备份。服务会自动按 24 小时间隔创建，也可以在「备份」页立即创建。
            </div>
            <div class="quick-actions">
              <el-button size="small" @click="$router.push({ name: 'clients' })">
                <el-icon><Key /></el-icon>
                <span>创建客户端 Token</span>
              </el-button>
              <el-button size="small" @click="$router.push({ name: 'settings' })">
                <el-icon><Setting /></el-icon>
                <span>查看生效配置</span>
              </el-button>
            </div>
          </div>
        </section>

        <section class="panel hosted-panel">
          <div class="panel-header">
            <h2>
              托管应用
              <span class="muted hosted-count">
                共 {{ hostedApps.length }} 个<span v-if="hostedCategoryCount">
                  · {{ hostedCategoryCount }} 个分类</span
                >
              </span>
            </h2>
            <el-button text type="primary" size="small" @click="$router.push({ name: 'apps' })">
              全部应用
              <el-icon><ArrowRight /></el-icon>
            </el-button>
          </div>
          <div class="panel-body">
            <div v-if="hostedError" class="empty-block compact">
              加载托管应用失败：{{ errorMessage(hostedError) }}
            </div>
            <div v-else-if="!hostedAppsData" class="empty-block compact">
              正在加载托管应用…
            </div>
            <div v-else-if="hostedApps.length === 0" class="empty-block compact">
              还没有托管应用。把单 HTML 页面放到数据目录的
              <code>apps/&lt;name&gt;/index.html</code> 即可自动出现。
            </div>
            <div v-else class="hosted-links">
              <a
                v-for="app in hostedApps.slice(0, 6)"
                :key="app.name"
                class="hosted-link"
                :style="hostedLinkStyle(app)"
                :href="hostedAppLink(app)"
                target="_blank"
                rel="noopener noreferrer"
              >
                <span class="hosted-link-icon" aria-hidden="true">
                  {{ app.icon || hostedAppInitial(app) }}
                </span>
                <span class="hosted-link-body">
                  <span class="hosted-link-title-row">
                    <span class="hosted-link-title" :title="app.title">{{ app.title }}</span>
                    <span v-if="app.featured" class="hosted-featured" title="精选应用">★</span>
                    <span v-if="app.badge" class="hosted-badge">{{ app.badge }}</span>
                  </span>
                  <span class="hosted-link-meta mono">
                    {{ app.category ? `${app.category} · ` : '' }}{{ app.url }}
                  </span>
                </span>
              </a>
              <span v-if="hostedApps.length > 6" class="muted hosted-more">
                还有 {{ hostedApps.length - 6 }} 个，点击「全部应用」查看
              </span>
            </div>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import {
  ArrowRight,
  Collection,
  Coin,
  DataLine,
  Document,
  Download,
  Key,
  Refresh,
  Setting,
  Timer,
  Box,
} from '@element-plus/icons-vue'
import { useQuery } from '@tanstack/vue-query'
import { computed, type Component } from 'vue'
import { getOverview } from '@/api/admin'
import { listHostedApps } from '@/api/apps'
import { errorMessage } from '@/api/http'
import type { HostedAppInfo } from '@/api/types'
import { formatBytes, formatDateTime, formatDuration, formatNumber } from '@/utils/format'
import { hostedAppAccent, hostedAppHref, hostedAppInitial } from '@/utils/hostedApps'

interface StatCard {
  label: string
  value: string
  valueTitle?: string
  sub: string
  icon: Component
  color: string
  soft: string
}

const { data, isFetching, error, refetch } = useQuery({
  queryKey: ['overview'],
  queryFn: ({ signal }) => getOverview(signal),
})

const {
  data: hostedAppsData,
  error: hostedError,
} = useQuery({
  queryKey: ['hostedApps'],
  queryFn: ({ signal }) => listHostedApps(signal),
})
const hostedApps = computed(() => hostedAppsData.value?.apps ?? [])
const hostedCategoryCount = computed(
  () => new Set(hostedApps.value.map((app) => app.category).filter(Boolean)).size,
)

function hostedLinkStyle(app: HostedAppInfo): Record<string, string> {
  return { '--app-accent': hostedAppAccent(app) }
}

function hostedAppLink(app: HostedAppInfo): string {
  return hostedAppHref(app, hostedAppsData.value?.apps_origin)
}

const cards = computed<StatCard[]>(() => {
  const overview = data.value
  if (!overview) return []
  return [
    {
      label: '服务版本',
      value: `v${overview.version}`,
      sub: `同步协议 v${overview.protocol_version}`,
      icon: Box,
      color: '#2f5bea',
      soft: 'rgba(47, 91, 234, 0.12)',
    },
    {
      label: '数据库大小',
      value: formatBytes(overview.database_size_bytes),
      sub: `主文件 ${formatBytes(overview.database_file_size_bytes)}`,
      icon: Coin,
      color: '#0f9f6e',
      soft: 'rgba(15, 159, 110, 0.12)',
    },
    {
      label: '集合数量',
      value: formatNumber(overview.collections_count),
      sub: 'kv 与 doc 命名空间',
      icon: Collection,
      color: '#7c3aed',
      soft: 'rgba(124, 58, 237, 0.12)',
    },
    {
      label: '存活记录',
      value: formatNumber(overview.records_count),
      sub: `墓碑 ${formatNumber(overview.tombstones_count)} 条`,
      icon: Document,
      color: '#0891b2',
      soft: 'rgba(8, 145, 178, 0.12)',
    },
    {
      label: '客户端',
      value: formatNumber(overview.clients_total ?? overview.clients_count),
      sub: `可用 ${formatNumber(overview.clients_count)} · 总计 ${formatNumber(overview.clients_total ?? overview.clients_count)}`,
      icon: Key,
      color: '#d97706',
      soft: 'rgba(217, 119, 6, 0.12)',
    },
    {
      label: '全局序号 head',
      value: `#${formatNumber(overview.head)}`,
      sub: `清理水位线 ${formatNumber(overview.tombstone_watermark)}`,
      icon: DataLine,
      color: '#db2777',
      soft: 'rgba(219, 39, 119, 0.12)',
    },
    {
      label: '运行时长',
      value: formatDuration(overview.uptime_seconds),
      sub: `启动于 ${formatDateTime(overview.started_at)}`,
      icon: Timer,
      color: '#4f46e5',
      soft: 'rgba(79, 70, 229, 0.12)',
    },
    {
      label: '备份',
      value: `${overview.backups_count} 份`,
      sub: overview.latest_backup ? `最近 ${formatDateTime(overview.latest_backup.created_at)}` : '尚未创建备份',
      icon: Download,
      color: '#059669',
      soft: 'rgba(5, 150, 105, 0.12)',
    },
  ]
})
</script>

<style scoped>
.stat-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
}

.stat-card {
  display: flex;
  align-items: flex-start;
  gap: 13px;
  min-height: 104px;
  padding: 16px;
  background: var(--dr-surface);
  border: 1px solid var(--dr-border);
  border-radius: var(--dr-radius);
  box-shadow: var(--dr-shadow-sm);
  min-width: 0;
}

.skeleton-card {
  display: block;
}

.stat-icon {
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border-radius: 10px;
  flex: none;
}

.stat-main {
  min-width: 0;
  flex: 1;
}

.stat-label {
  font-size: 12.5px;
  color: var(--dr-text-muted);
}

.stat-value {
  margin-top: 2px;
  font-size: 21px;
  font-weight: 700;
  letter-spacing: -0.02em;
  line-height: 1.3;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.stat-sub {
  margin-top: 3px;
  font-size: 12px;
  color: var(--dr-text-muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.overview-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(0, 0.9fr);
  gap: 16px;
}

.latest-backup {
  padding: 14px;
  border-radius: 10px;
  background: var(--dr-surface-2);
  border: 1px solid var(--dr-border);
}

.backup-file {
  font-size: 13px;
  font-weight: 600;
  color: var(--dr-primary);
  word-break: break-all;
}

.backup-meta {
  margin-top: 4px;
  font-size: 12.5px;
}

.backup-count {
  margin: 10px 0 0;
  font-size: 12.5px;
}

.quick-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 16px;
}

.empty-block.compact {
  padding: 22px 14px;
  border: 1px dashed var(--dr-border-strong);
  border-radius: 10px;
  font-size: 13px;
}

.hosted-panel {
  grid-column: 1 / -1;
}

.hosted-count {
  margin-left: 6px;
  font-size: 12px;
  font-weight: 400;
}

.hosted-links {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 10px;
}

.hosted-link {
  --app-accent: var(--dr-primary);
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  padding: 10px 12px;
  border: 1px solid var(--dr-border);
  border-radius: 9px;
  background: var(--dr-surface-2);
  transition:
    border-color 0.15s ease,
    background-color 0.15s ease;
}

.hosted-link:hover {
  border-color: var(--app-accent);
  background: color-mix(in srgb, var(--app-accent) 9%, var(--dr-surface));
}

.hosted-link-icon {
  display: grid;
  place-items: center;
  flex: none;
  width: 32px;
  height: 32px;
  border-radius: 9px;
  background: linear-gradient(
    150deg,
    color-mix(in srgb, var(--app-accent) 86%, #ffffff),
    var(--app-accent)
  );
  color: #ffffff;
  font-size: 15px;
  font-weight: 700;
  line-height: 1;
}

.hosted-link-body {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.hosted-link-title-row {
  display: flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.hosted-link-title {
  min-width: 0;
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.hosted-featured {
  flex: none;
  color: #d97706;
  font-size: 11px;
  line-height: 1;
}

.hosted-badge {
  flex: none;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
  font-size: 10px;
  font-weight: 600;
  line-height: 16px;
}

.hosted-link-meta {
  color: var(--dr-text-muted);
  font-size: 11px;
  word-break: break-all;
}

.hosted-more {
  grid-column: 1 / -1;
  font-size: 12px;
}

.error-panel {
  padding: 10px;
}

@media (max-width: 1200px) {
  .stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .overview-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .stat-grid {
    grid-template-columns: 1fr;
  }
}
</style>
