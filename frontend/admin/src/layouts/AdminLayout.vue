<template>
  <div class="admin-shell" :class="{ 'is-collapsed': ui.sidebarCollapsed }">
    <aside class="sidebar">
      <router-link class="brand" :to="{ name: 'overview' }" aria-label="dataroost 管理台">
        <span class="brand-mark" aria-hidden="true">
          <svg viewBox="0 0 64 64" width="30" height="30">
            <defs>
              <linearGradient id="brand-g" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stop-color="#38bdf8" />
                <stop offset="1" stop-color="#2f5bea" />
              </linearGradient>
            </defs>
            <rect width="64" height="64" rx="14" fill="url(#brand-g)" />
            <path d="M14 40c0-9 8-16 18-16s18 7 18 16v6H14z" fill="#0f172a" />
            <circle cx="24" cy="36" r="2.6" fill="#e2e8f0" />
            <circle cx="40" cy="36" r="2.6" fill="#e2e8f0" />
            <path
              d="M28 46l4 6 4-6"
              fill="none"
              stroke="#fbbf24"
              stroke-width="3"
              stroke-linecap="round"
              stroke-linejoin="round"
            />
          </svg>
        </span>
        <span class="brand-text">
          <span class="brand-name">dataroost</span>
          <span class="brand-sub">本地数据中枢</span>
        </span>
      </router-link>

      <nav class="nav" aria-label="主导航">
        <router-link
          v-for="item in navItems"
          :key="item.name"
          :to="item.to"
          class="nav-item"
          :class="{ active: isActive(item) }"
          :title="ui.sidebarCollapsed ? item.label : undefined"
        >
          <el-icon :size="18"><component :is="item.icon" /></el-icon>
          <span class="nav-label">{{ item.label }}</span>
          <span v-if="item.badge" class="nav-dot" aria-hidden="true" />
        </router-link>
      </nav>

      <div class="sidebar-foot">
        <div class="version-chip">
          <span class="version-dot" />
          <span class="nav-label">v{{ appVersion }} · 纯内网运行</span>
        </div>
      </div>
    </aside>

    <div class="main-column">
      <header class="topbar">
        <div class="topbar-left">
          <button
            class="icon-button"
            type="button"
            :aria-label="ui.sidebarCollapsed ? '展开侧边栏' : '收起侧边栏'"
            @click="ui.toggleSidebar()"
          >
            <el-icon :size="18">
              <Expand v-if="ui.sidebarCollapsed" />
              <Fold v-else />
            </el-icon>
          </button>
          <div class="topbar-title">
            <h1>{{ pageTitle }}</h1>
          </div>
        </div>
        <div class="topbar-right">
          <el-dropdown trigger="click" placement="bottom-end" @command="handleThemeCommand">
            <button
              class="icon-button"
              type="button"
              :aria-label="`主题模式：${themeModeLabel}`"
              :title="`主题模式：${themeModeLabel}`"
            >
              <el-icon :size="17"><component :is="themeIcon" /></el-icon>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item
                  command="light"
                  class="theme-menu-item"
                  :class="{ 'is-active': ui.themeMode === 'light' }"
                >
                  <el-icon><Sunny /></el-icon>
                  <span>浅色</span>
                </el-dropdown-item>
                <el-dropdown-item
                  command="dark"
                  class="theme-menu-item"
                  :class="{ 'is-active': ui.themeMode === 'dark' }"
                >
                  <el-icon><Moon /></el-icon>
                  <span>深色</span>
                </el-dropdown-item>
                <el-dropdown-item
                  command="system"
                  class="theme-menu-item"
                  :class="{ 'is-active': ui.themeMode === 'system' }"
                >
                  <el-icon><Monitor /></el-icon>
                  <span>跟随系统</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <span class="admin-chip">
            <span class="admin-avatar" aria-hidden="true">A</span>
            <span class="admin-chip-label">管理员</span>
          </span>
          <el-button text :loading="loggingOut" @click="handleLogout">
            <el-icon><SwitchButton /></el-icon>
            <span>退出</span>
          </el-button>
        </div>
      </header>

      <main class="content">
        <router-view v-slot="{ Component }">
          <transition name="fade" mode="out-in">
            <component :is="Component" />
          </transition>
        </router-view>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import {
  Collection,
  Download,
  Expand,
  Fold,
  Key,
  Monitor,
  Moon,
  Odometer,
  Setting,
  Sunny,
  SwitchButton,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSessionStore } from '@/stores/session'
import { useUiStore, type ThemeMode } from '@/stores/ui'

interface NavItem {
  name: string
  label: string
  icon: Component
  to: { name: string }
  prefix?: string
  badge?: boolean
}

const route = useRoute()
const router = useRouter()
const ui = useUiStore()
const session = useSessionStore()
const loggingOut = ref(false)
const appVersion = __APP_VERSION__

const navItems: NavItem[] = [
  { name: 'overview', label: '概览', icon: Odometer, to: { name: 'overview' } },
  {
    name: 'collections',
    label: '集合管理',
    icon: Collection,
    to: { name: 'collections' },
    prefix: '/collections',
  },
  {
    name: 'clients',
    label: '客户端与 Token',
    icon: Key,
    to: { name: 'clients' },
    prefix: '/clients',
  },
  { name: 'backups', label: '备份', icon: Download, to: { name: 'backups' }, prefix: '/backups' },
  { name: 'settings', label: '设置', icon: Setting, to: { name: 'settings' }, prefix: '/settings' },
]

function isActive(item: NavItem): boolean {
  if (item.prefix) return route.path === item.prefix || route.path.startsWith(`${item.prefix}/`)
  return route.name === item.name
}

const themeModeLabel = computed(() => {
  if (ui.themeMode === 'light') return '浅色'
  if (ui.themeMode === 'dark') return '深色'
  return '跟随系统'
})

const themeIcon = computed<Component>(() => {
  if (ui.themeMode === 'light') return Sunny
  if (ui.themeMode === 'dark') return Moon
  return Monitor
})

function handleThemeCommand(command: string | number | object): void {
  if (command === 'light' || command === 'dark' || command === 'system') {
    ui.setThemeMode(command as ThemeMode)
  }
}

const pageTitle = computed(() => {
  const map: Record<string, string> = {
    overview: '概览',
    collections: '集合管理',
    records: `记录列表${route.params.name ? ` · ${String(route.params.name)}` : ''}`,
    'record-detail': '记录详情',
    'record-versions': '版本历史',
    clients: '客户端与 Token',
    backups: '备份',
    settings: '设置',
    'not-found': '页面不存在',
  }
  return map[String(route.name ?? '')] ?? 'dataroost 管理台'
})

async function handleLogout(): Promise<void> {
  loggingOut.value = true
  try {
    await session.logout()
    ElMessage.success('已退出登录')
    await router.replace({ name: 'login' })
  } catch {
    // Session is cleared locally even if the request fails.
    await router.replace({ name: 'login' })
  } finally {
    loggingOut.value = false
  }
}
</script>

<style scoped>
.admin-shell {
  display: grid;
  grid-template-columns: 236px minmax(0, 1fr);
  height: 100%;
  min-height: 100vh;
  transition: grid-template-columns 0.18s ease;
}

.admin-shell.is-collapsed {
  grid-template-columns: 72px minmax(0, 1fr);
}

.sidebar {
  display: flex;
  flex-direction: column;
  background: linear-gradient(180deg, var(--dr-sidebar-bg) 0%, var(--dr-sidebar-bg-2) 100%);
  color: var(--dr-sidebar-text);
  padding: 18px 12px 14px;
  gap: 18px;
  overflow: hidden;
  position: sticky;
  top: 0;
  height: 100vh;
  border-right: 1px solid var(--dr-sidebar-border);
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 4px 8px 14px;
  border-bottom: 1px solid var(--dr-sidebar-border);
  color: var(--dr-sidebar-text-active);
  min-width: 0;
}

.brand-mark {
  display: grid;
  place-items: center;
  flex: none;
  border-radius: 10px;
  box-shadow: 0 8px 20px -8px rgba(56, 189, 248, 0.6);
}

.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
  white-space: nowrap;
}

.brand-name {
  font-size: 17px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.brand-sub {
  margin-top: 3px;
  font-size: 11px;
  color: var(--dr-sidebar-text);
  letter-spacing: 0.04em;
}

.nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 11px;
  height: 42px;
  padding: 0 12px;
  border-radius: 9px;
  color: var(--dr-sidebar-text);
  font-size: 13.5px;
  font-weight: 500;
  white-space: nowrap;
  transition:
    background-color 0.15s ease,
    color 0.15s ease;
}

.nav-item:hover {
  background: rgba(148, 163, 184, 0.1);
  color: var(--dr-sidebar-text-active);
}

.nav-item.active {
  background: linear-gradient(90deg, rgba(47, 91, 234, 0.32), rgba(47, 91, 234, 0.12));
  color: #ffffff;
  box-shadow: inset 2px 0 0 #38bdf8;
}

.nav-label {
  overflow: hidden;
  text-overflow: ellipsis;
}

.nav-dot {
  margin-left: auto;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #fbbf24;
}

.sidebar-foot {
  border-top: 1px solid var(--dr-sidebar-border);
  padding-top: 12px;
}

.version-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 10px;
  font-size: 11.5px;
  color: var(--dr-sidebar-text);
  white-space: nowrap;
}

.version-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #34d399;
  flex: none;
}

.is-collapsed .brand-text,
.is-collapsed .nav-label,
.is-collapsed .nav-dot {
  display: none;
}

.is-collapsed .sidebar {
  padding-left: 10px;
  padding-right: 10px;
}

.is-collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.is-collapsed .brand {
  justify-content: center;
  padding-left: 0;
  padding-right: 0;
}

.is-collapsed .version-chip {
  justify-content: center;
  padding: 0;
}

.main-column {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 100vh;
  background-image: var(--dr-bg-accent);
  background-color: var(--dr-bg);
}

.topbar {
  position: sticky;
  top: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  height: 58px;
  padding: 0 22px;
  background: var(--dr-surface);
  background: color-mix(in srgb, var(--dr-surface) 88%, transparent);
  backdrop-filter: blur(10px);
  border-bottom: 1px solid var(--dr-border);
}

.topbar-left,
.topbar-right {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.topbar-title h1 {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.icon-button {
  display: inline-grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 9px;
  border: 1px solid transparent;
  background: transparent;
  color: var(--dr-text-secondary);
  cursor: pointer;
  transition: background-color 0.15s ease;
}

.icon-button:hover {
  background: var(--dr-surface-3);
  color: var(--dr-text);
}

.admin-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 4px 10px 4px 5px;
  border: 1px solid var(--dr-border);
  border-radius: 999px;
  font-size: 12.5px;
  color: var(--dr-text-secondary);
  background: var(--dr-surface);
}

.admin-avatar {
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: linear-gradient(135deg, #38bdf8, #2f5bea);
  color: #fff;
  font-size: 11px;
  font-weight: 700;
}

.content {
  flex: 1;
  padding: 24px 26px 36px;
  min-width: 0;
}

@media (max-width: 900px) {
  .admin-shell {
    grid-template-columns: 72px minmax(0, 1fr);
  }

  .brand-text,
  .nav-label,
  .nav-dot {
    display: none;
  }

  .sidebar {
    padding-left: 10px;
    padding-right: 10px;
  }

  .nav-item {
    justify-content: center;
    padding: 0;
  }

  .brand {
    justify-content: center;
    padding-left: 0;
    padding-right: 0;
  }

  .admin-chip-label {
    display: none;
  }

  .content {
    padding: 18px 14px 28px;
  }
}
</style>
