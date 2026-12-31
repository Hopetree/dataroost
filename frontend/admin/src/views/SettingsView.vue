<template>
  <div class="page">
    <div class="page-heading">
      <div>
        <h1>设置（只读）</h1>
        <p>以下为当前进程生效的配置。修改配置请编辑配置文件并重启服务，管理台不提供在线修改。</p>
      </div>
      <div class="page-actions">
        <el-button :loading="isFetching" @click="() => refetch()">
          <el-icon><Refresh /></el-icon>
          <span>刷新</span>
        </el-button>
      </div>
    </div>

    <div v-if="error" class="panel">
      <el-result icon="error" title="加载设置失败" :sub-title="errorMessage(error)">
        <template #extra>
          <el-button type="primary" @click="() => refetch()">重试</el-button>
        </template>
      </el-result>
    </div>

    <template v-else-if="settings">
      <div class="settings-grid">
        <section class="panel">
          <div class="panel-header">
            <h2>网络与安全</h2>
            <el-tag :type="settings.server.tls_enabled ? 'success' : 'info'" size="small" effect="light">
              {{ settings.server.tls_enabled ? 'HTTPS 已启用' : 'HTTP（本机）' }}
            </el-tag>
          </div>
          <div class="panel-body">
            <dl class="kv-list">
              <dt>监听地址</dt>
              <dd class="mono">{{ settings.server.host }}:{{ settings.server.port }}</dd>
              <dt>托管应用来源</dt>
              <dd class="mono">
                :{{ settings.server.apps_port }}
                <span v-if="settings.server.apps_public_url" class="muted">
                  （公开地址 {{ settings.server.apps_public_url }}）
                </span>
              </dd>
              <dt>AI 上游 HTTPS 校验</dt>
              <dd>
                {{ settings.ai.ssl_verify_enabled ? (settings.ai.ca_file ? '已开启（私有 CA）' : '已开启（系统 CA）') : '未开启（默认兼容自签模型）' }}
              </dd>
              <dt>允许的 Host</dt>
              <dd class="tag-row">
                <el-tag v-for="host in settings.server.allowed_hosts" :key="host" size="small" effect="plain">
                  {{ host }}
                </el-tag>
              </dd>
              <dt>CORS 允许来源</dt>
              <dd>
                <div v-if="settings.server.cors_allowed_origins.length" class="tag-row">
                  <el-tag
                    v-for="origin in settings.server.cors_allowed_origins"
                    :key="origin"
                    size="small"
                    effect="plain"
                  >
                    {{ origin }}
                  </el-tag>
                </div>
                <span v-else class="muted">未配置（默认关闭；管理 API 永不跨域）</span>
              </dd>
              <dt>TLS</dt>
              <dd>{{ settings.server.tls_enabled ? '已配置证书与私钥' : '未配置（可选，局域网模式建议启用）' }}</dd>
              <dt>管理会话有效期</dt>
              <dd>{{ settings.auth.admin_session_ttl_hours }} 小时</dd>
            </dl>
          </div>
        </section>

        <section class="panel">
          <div class="panel-header">
            <h2>数据目录</h2>
            <el-button size="small" text @click="copyConfigHint">复制配置提示</el-button>
          </div>
          <div class="panel-body">
            <dl class="kv-list">
              <dt>数据目录</dt>
              <dd class="mono path">{{ settings.paths.data_dir }}</dd>
              <dt>数据库</dt>
              <dd class="mono path">{{ settings.paths.database }}</dd>
              <dt>备份目录</dt>
              <dd class="mono path">{{ settings.paths.backups_dir }}</dd>
              <dt>托管应用目录</dt>
              <dd class="mono path">{{ settings.paths.apps_dir }}</dd>
              <dt>日志目录</dt>
              <dd class="mono path">{{ settings.paths.logs_dir }}</dd>
            </dl>
            <p class="config-hint muted">
              默认配置文件位于 <code>~/.config/dataroost/config.toml</code>，可用
              <code>--config</code> 覆盖；示例见发布包中的 <code>config.example.toml</code>。
            </p>
          </div>
        </section>
      </div>

      <section class="panel">
        <div class="panel-header">
          <h2>平台标识</h2>
        </div>
        <div class="panel-body no-pad">
          <el-table :data="brandingRows" style="width: 100%">
            <el-table-column prop="label" label="配置项" min-width="220" />
            <el-table-column prop="key" label="配置键" min-width="290">
              <template #default="{ row }">
                <span class="mono muted cell-nowrap">{{ row.key }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="value" label="生效值" width="170">
              <template #default="{ row }">
                <span class="value">{{ row.value }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="hint" label="说明" min-width="260" />
          </el-table>
        </div>
      </section>

      <section class="panel">
        <div class="panel-header">
          <h2>请求与数据限制</h2>
        </div>
        <div class="panel-body no-pad">
          <el-table :data="limitRows" style="width: 100%">
            <el-table-column prop="label" label="配置项" min-width="220" />
            <el-table-column prop="key" label="配置键" min-width="290">
              <template #default="{ row }">
                <span class="mono muted cell-nowrap">{{ row.key }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="value" label="生效值" width="170">
              <template #default="{ row }">
                <span class="mono value cell-nowrap">{{ row.value }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="hint" label="说明" min-width="260" />
          </el-table>
        </div>
      </section>

      <section class="panel">
        <div class="panel-header">
          <h2>数据保留与维护</h2>
        </div>
        <div class="panel-body no-pad">
          <el-table :data="retentionRows" style="width: 100%">
            <el-table-column prop="label" label="配置项" min-width="220" />
            <el-table-column prop="key" label="配置键" min-width="290">
              <template #default="{ row }">
                <span class="mono muted cell-nowrap">{{ row.key }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="value" label="生效值" width="170">
              <template #default="{ row }">
                <span class="mono value cell-nowrap">{{ row.value }}</span>
              </template>
            </el-table-column>
            <el-table-column prop="hint" label="说明" min-width="260" />
          </el-table>
        </div>
      </section>
    </template>

    <div v-else class="panel">
      <div class="panel-body">
        <el-skeleton animated :rows="8" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { Refresh } from '@element-plus/icons-vue'
import { useQuery } from '@tanstack/vue-query'
import { ElMessage } from 'element-plus'
import { computed } from 'vue'
import { getSettings } from '@/api/admin'
import { errorMessage } from '@/api/http'
import { copyText } from '@/utils/clipboard'
import { formatBytes, formatDays, formatNumber } from '@/utils/format'

interface SettingRow {
  label: string
  key: string
  value: string
  hint: string
}

const { data, isFetching, error, refetch } = useQuery({
  queryKey: ['settings'],
  queryFn: ({ signal }) => getSettings(signal),
})
const settings = computed(() => data.value?.settings)

const limitRows = computed<SettingRow[]>(() => {
  const limits = settings.value?.limits
  if (!limits) return []
  return [
    {
      label: '单条 payload 上限',
      key: 'limits.max_payload_bytes',
      value: `${formatNumber(limits.max_payload_bytes)} B`,
      hint: `规范化 UTF-8 JSON 字节数（约 ${formatBytes(limits.max_payload_bytes)}）`,
    },
    {
      label: '单请求体上限',
      key: 'limits.max_request_bytes',
      value: `${formatNumber(limits.max_request_bytes)} B`,
      hint: `同时校验 Content-Length 与实际读取字节（约 ${formatBytes(limits.max_request_bytes)}）`,
    },
    {
      label: '应用上传包上限',
      key: 'limits.max_app_upload_bytes',
      value: `${formatNumber(limits.max_app_upload_bytes)} B`,
      hint: `托管应用 HTML/ZIP 上传请求体上限（约 ${formatBytes(limits.max_app_upload_bytes)}）`,
    },
    {
      label: '集合导入文件上限',
      key: 'limits.max_import_bytes',
      value: `${formatNumber(limits.max_import_bytes)} B`,
      hint: `集合 JSON/NDJSON 导入请求体上限（约 ${formatBytes(limits.max_import_bytes)}）`,
    },
    {
      label: '单批 mutation 上限',
      key: 'limits.max_batch_items',
      value: formatNumber(limits.max_batch_items),
      hint: 'POST /api/v1/batch 一次最多包含的 mutation 数',
    },
    {
      label: '拉取分页默认值',
      key: 'limits.pull_page_size',
      value: formatNumber(limits.pull_page_size),
      hint: '/changes 未传 limit 时的默认条数',
    },
    {
      label: '拉取分页上限',
      key: 'limits.pull_page_size_max',
      value: formatNumber(limits.pull_page_size_max),
      hint: '/changes 允许的最大 limit',
    },
    {
      label: '管理台分页默认值',
      key: 'limits.admin_page_size',
      value: formatNumber(limits.admin_page_size),
      hint: '记录、版本等管理接口的默认 limit',
    },
    {
      label: '管理台分页上限',
      key: 'limits.admin_page_size_max',
      value: formatNumber(limits.admin_page_size_max),
      hint: '管理接口允许的最大 limit',
    },
    {
      label: 'JSON 嵌套深度上限',
      key: 'limits.json_max_depth',
      value: formatNumber(limits.json_max_depth),
      hint: '对象/数组嵌套层数上限，超出会被拒绝',
    },
  ]
})

const retentionRows = computed<SettingRow[]>(() => {
  const retention = settings.value?.retention
  if (!retention) return []
  return [
    {
      label: '每条记录保留版本数',
      key: 'retention.versions_per_record',
      value: formatNumber(retention.versions_per_record),
      hint: '保留最新 N 个版本，当前版本永不清理',
    },
    {
      label: '版本保留天数',
      key: 'retention.version_retention_days',
      value: formatDays(retention.version_retention_days),
      hint: '超过天数的旧版本会被清理',
    },
    {
      label: '墓碑保留天数',
      key: 'retention.tombstone_retention_days',
      value: formatDays(retention.tombstone_retention_days),
      hint: '清理后推进 tombstone_watermark，老游标客户端需重同步',
    },
    {
      label: '幂等结果保留天数',
      key: 'retention.mutation_retention_days',
      value: formatDays(retention.mutation_retention_days),
      hint: '不得短于墓碑保留天数',
    },
    {
      label: '审计日志保留天数',
      key: 'retention.change_log_retention_days',
      value: formatDays(retention.change_log_retention_days),
      hint: '仅清理审计行，不影响 seq 递增与增量拉取',
    },
    {
      label: '本地保留备份份数',
      key: 'retention.backup_keep',
      value: formatNumber(retention.backup_keep),
      hint: '常规备份保留最近 N 份；安全副本不自动清理',
    },
    {
      label: '维护任务间隔',
      key: 'retention.maintenance_interval_hours',
      value: `${retention.maintenance_interval_hours} 小时`,
      hint: '进程内循环执行清理与自动备份检查',
    },
  ]
})

const brandingRows = computed<SettingRow[]>(() => {
  const branding = settings.value?.branding
  if (!branding) return []
  return [
    {
      label: '平台名称',
      key: 'branding.name',
      value: branding.name,
      hint: '显示在登录页、侧边栏与浏览器标题；修改配置并重启服务后生效',
    },
    {
      label: '平台描述',
      key: 'branding.description',
      value: branding.description,
      hint: '显示在登录页与侧边栏；修改配置并重启服务后生效',
    },
  ]
})

async function copyConfigHint(): Promise<void> {
  const ok = await copyText('~/.config/dataroost/config.toml')
  if (ok) ElMessage.success('已复制默认配置路径')
  else ElMessage.warning('复制失败')
}
</script>

<style scoped>
.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.path {
  font-size: 12.5px;
}

.config-hint {
  margin: 16px 0 0;
  font-size: 12.5px;
  line-height: 1.7;
}

.config-hint code {
  padding: 1px 5px;
  border-radius: 5px;
  background: var(--dr-surface-3);
  font-size: 12px;
}

.no-pad {
  padding: 0;
}

.value {
  font-size: 12.5px;
  font-weight: 600;
}

@media (max-width: 1000px) {
  .settings-grid {
    grid-template-columns: 1fr;
  }
}
</style>
