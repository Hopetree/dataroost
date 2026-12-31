<template>
  <div class="admin-shell" :class="{ 'is-collapsed': ui.sidebarCollapsed }">
    <aside class="sidebar">
      <router-link
        class="brand"
        :to="{ name: 'overview' }"
        :aria-label="`${branding.name} 管理台`"
      >
        <span class="brand-mark" aria-hidden="true">
          <BrandMark :size="23" />
        </span>
        <span class="brand-text">
          <span class="brand-name" :title="branding.name">{{ branding.name }}</span>
          <span class="brand-sub" :title="branding.description">{{ branding.description }}</span>
        </span>
      </router-link>

      <nav class="nav" aria-label="主导航">
        <router-link
          v-for="item in navItems"
          :key="item.name"
          :to="item.to!"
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
          <el-button class="ai-entry-button" text @click="aiDrawerOpen = true">
            <el-icon><ChatDotRound /></el-icon>
            <span class="ai-entry-label">AI 助手</span>
          </el-button>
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
          <el-dropdown trigger="click" placement="bottom-end" @command="handleAdminCommand">
            <button
              type="button"
              class="admin-chip admin-menu-trigger"
              aria-label="管理员菜单"
              title="管理员菜单"
            >
              <span class="admin-avatar" aria-hidden="true">A</span>
              <span class="admin-chip-label">管理员</span>
            </button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="change-password">
                  <el-icon><Key /></el-icon>
                  <span>修改密码</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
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
    <AiAssistantDrawer v-model="aiDrawerOpen" />

    <el-dialog
      v-model="passwordVisible"
      title="修改密码"
      width="440px"
      :close-on-click-modal="false"
      destroy-on-close
      @closed="resetPasswordForm"
    >
      <el-form label-position="top" @submit.prevent="submitPasswordChange">
        <el-form-item label="当前密码" required>
          <el-input
            v-model="passwordForm.current"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入当前密码"
          />
        </el-form-item>
        <el-form-item label="新密码" required>
          <el-input
            v-model="passwordForm.next"
            type="password"
            show-password
            autocomplete="new-password"
            maxlength="1024"
            placeholder="请输入新密码（至少 8 个字符）"
          />
        </el-form-item>
        <el-form-item label="确认新密码" required>
          <el-input
            v-model="passwordForm.confirm"
            type="password"
            show-password
            autocomplete="new-password"
            maxlength="1024"
            placeholder="请再次输入新密码"
          />
        </el-form-item>
        <p class="password-hint muted">
          修改成功后，其他设备上的管理会话会立即失效，当前会话保持登录。
        </p>
      </el-form>
      <template #footer>
        <el-button @click="passwordVisible = false">取消</el-button>
        <el-button type="primary" :loading="changingPassword" @click="submitPasswordChange">
          确认修改
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import {
  ChatDotRound,
  Collection,
  Download,
  Expand,
  Fold,
  Grid,
  Key,
  Monitor,
  Moon,
  Odometer,
  Operation,
  Setting,
  Sunny,
  SwitchButton,
  Tickets,
} from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { computed, reactive, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { changePassword } from '@/api/admin'
import { errorMessage } from '@/api/http'
import AiAssistantDrawer from '@/components/AiAssistantDrawer.vue'
import BrandMark from '@/components/BrandMark.vue'
import { useBrandingStore } from '@/stores/branding'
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
const branding = useBrandingStore()
const loggingOut = ref(false)
const aiDrawerOpen = ref(false)
const appVersion = __APP_VERSION__

const navItems: NavItem[] = [
  { name: 'overview', label: '概览', icon: Odometer, to: { name: 'overview' } },
  { name: 'apps', label: '托管应用', icon: Grid, to: { name: 'apps' }, prefix: '/apps' },
  {
    name: 'collections',
    label: '集合管理',
    icon: Collection,
    to: { name: 'collections' },
    prefix: '/collections',
  },
  {
    name: 'audit',
    label: '审计日志',
    icon: Tickets,
    to: { name: 'audit' },
    prefix: '/audit',
  },
  {
    name: 'clients',
    label: '客户端',
    icon: Key,
    to: { name: 'clients' },
    prefix: '/clients',
  },
  {
    name: 'ai',
    label: 'AI 管理',
    icon: Operation,
    to: { name: 'ai' },
    prefix: '/ai',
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
    apps: '托管应用',
    collections: '集合管理',
    records: `记录列表${route.params.name ? ` · ${String(route.params.name)}` : ''}`,
    'record-detail': '记录详情',
    'record-versions': '版本历史',
    clients: '客户端',
    audit: '审计日志',
    ai: 'AI 管理',
    backups: '备份',
    settings: '设置',
    'not-found': '页面不存在',
  }
  return map[String(route.name ?? '')] ?? `${branding.name} 管理台`
})

const passwordVisible = ref(false)
const changingPassword = ref(false)
const passwordForm = reactive({ current: '', next: '', confirm: '' })

function resetPasswordForm(): void {
  passwordForm.current = ''
  passwordForm.next = ''
  passwordForm.confirm = ''
}

function handleAdminCommand(command: string | number | object): void {
  if (command === 'change-password') {
    resetPasswordForm()
    passwordVisible.value = true
  }
}

async function submitPasswordChange(): Promise<void> {
  if (changingPassword.value) return
  const current = passwordForm.current
  const next = passwordForm.next
  if (!current) {
    ElMessage.warning('请输入当前密码')
    return
  }
  if (next.length < 8) {
    ElMessage.warning('新密码至少需要 8 个字符')
    return
  }
  if (next.length > 1024) {
    ElMessage.warning('新密码不能超过 1024 个字符')
    return
  }
  if (!next.trim()) {
    ElMessage.warning('新密码不能只包含空白字符')
    return
  }
  if (next !== passwordForm.confirm) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  if (next === current) {
    ElMessage.warning('新密码不能与当前密码相同')
    return
  }
  changingPassword.value = true
  try {
    await changePassword({ current_password: current, new_password: next })
    ElMessage.success('密码已修改，其他管理会话已失效')
    passwordVisible.value = false
    resetPasswordForm()
  } catch (error) {
    ElMessage.error(errorMessage(error))
  } finally {
    changingPassword.value = false
  }
}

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
  grid-template-columns: 200px minmax(0, 1fr);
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
  padding: 0 12px 14px;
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
  flex: none;
  gap: 10px;
  height: 58px;
  margin: 0 -12px;
  padding: 0 20px;
  border-bottom: 1px solid var(--dr-sidebar-border);
  color: var(--dr-sidebar-text-active);
  min-width: 0;
}

.brand-mark {
  display: grid;
  place-items: center;
  flex: none;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  background: linear-gradient(150deg, #1b3560, #081426);
  border: 1px solid rgba(148, 163, 184, 0.22);
  color: #f3f7fd;
  --brand-amber: #ffb547;
  box-shadow: 0 8px 20px -10px rgba(0, 0, 0, 0.7);
}

.brand-text {
  display: flex;
  flex-direction: column;
  min-width: 0;
  line-height: 1.2;
  white-space: nowrap;
}

.brand-name,
.brand-sub {
  overflow: hidden;
  text-overflow: ellipsis;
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
  margin-left: -10px;
  margin-right: -10px;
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

.ai-entry-button {
  border-radius: 999px;
  color: var(--dr-primary);
  font-weight: 550;
}

.ai-entry-button:hover {
  background: var(--dr-primary-soft);
  color: var(--dr-primary);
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

.admin-menu-trigger {
  cursor: pointer;
  font-family: inherit;
  transition:
    border-color 0.15s ease,
    color 0.15s ease,
    background-color 0.15s ease;
}

.admin-menu-trigger:hover {
  border-color: var(--dr-primary);
  color: var(--dr-primary);
}

.password-hint {
  margin: 2px 0 0;
  font-size: 12px;
  line-height: 1.6;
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
    margin-left: -10px;
    margin-right: -10px;
    padding-left: 0;
    padding-right: 0;
  }

  .admin-chip-label,
  .ai-entry-label {
    display: none;
  }

  .content {
    padding: 18px 14px 28px;
  }
}
</style>
