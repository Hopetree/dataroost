<template>
  <div class="login-page">
    <div class="login-glow" aria-hidden="true" />
    <main class="login-card">
      <header class="login-brand">
        <span class="login-mark" aria-hidden="true">
          <svg viewBox="0 0 64 64" width="40" height="40">
            <defs>
              <linearGradient id="login-g" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stop-color="#38bdf8" />
                <stop offset="1" stop-color="#2f5bea" />
              </linearGradient>
            </defs>
            <rect width="64" height="64" rx="14" fill="url(#login-g)" />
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
        <div>
          <h1>dataroost</h1>
          <p>本地 JSON 数据中枢 · 管理台</p>
        </div>
      </header>

      <el-alert
        v-if="store.bootstrapError === 'not_initialized'"
        class="login-alert"
        type="warning"
        :closable="false"
        show-icon
        title="服务尚未初始化管理员"
      >
        <p class="alert-text">请先在运行服务的机器上执行以下命令设置管理员密码（没有默认密码）：</p>
        <div class="command-box">
          <code>python3.12 -B -m dataroost init</code>
          <el-button size="small" text @click="copyInitCommand">
            {{ copied ? '已复制' : '复制' }}
          </el-button>
        </div>
        <el-button size="small" :loading="checking" @click="retryBootstrap">重新检查</el-button>
      </el-alert>

      <el-alert
        v-else-if="store.bootstrapError"
        class="login-alert"
        type="error"
        :closable="false"
        show-icon
        title="无法连接 dataroost 服务"
      >
        <p class="alert-text">请确认服务已启动，并且通过当前地址访问（默认 http://127.0.0.1:8787/admin/）。</p>
        <el-button size="small" :loading="checking" @click="retryBootstrap">重试</el-button>
      </el-alert>

      <el-form
        v-if="store.bootstrapError !== 'not_initialized'"
        class="login-form"
        label-position="top"
        @submit.prevent="handleSubmit"
      >
        <el-form-item label="管理员密码">
          <el-input
            v-model="password"
            type="password"
            size="large"
            show-password
            autocomplete="current-password"
            placeholder="请输入管理员密码"
            :disabled="loading"
            autofocus
          />
        </el-form-item>
        <el-alert
          v-if="errorText"
          class="form-error"
          type="error"
          :closable="false"
          show-icon
          :title="errorText"
        />
        <el-button
          type="primary"
          size="large"
          class="submit-button"
          native-type="submit"
          :loading="loading"
          :disabled="!password"
        >
          登录管理台
        </el-button>
      </el-form>

      <footer class="login-foot">
        <span>纯内网 · 本地自用 · v{{ appVersion }}</span>
      </footer>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ElMessage } from 'element-plus'
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, errorMessage } from '@/api/http'
import { useSessionStore } from '@/stores/session'
import { copyText } from '@/utils/clipboard'

const store = useSessionStore()
const route = useRoute()
const router = useRouter()
const password = ref('')
const loading = ref(false)
const checking = ref(false)
const errorText = ref('')
const copied = ref(false)
const appVersion = __APP_VERSION__

async function handleSubmit(): Promise<void> {
  if (!password.value || loading.value) return
  loading.value = true
  errorText.value = ''
  try {
    await store.login(password.value)
    password.value = ''
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : ''
    const target = redirect.startsWith('/') && !redirect.startsWith('//') ? redirect : '/'
    await router.replace(target)
  } catch (error) {
    if (error instanceof ApiError) {
      if (error.status === 429) {
        const wait = error.details.retry_after_seconds ?? error.retryAfter
        errorText.value = wait ? `登录失败次数过多，请在 ${wait} 秒后重试` : error.message
      } else if (error.code === 'not_initialized') {
        store.bootstrapError = 'not_initialized'
      } else if (error.status === 401) {
        errorText.value = '密码错误，请重试'
      } else {
        errorText.value = error.message
      }
    } else {
      errorText.value = errorMessage(error)
    }
  } finally {
    loading.value = false
  }
}

async function retryBootstrap(): Promise<void> {
  checking.value = true
  try {
    const ok = await store.fetchSession()
    if (ok) await router.replace({ name: 'overview' })
  } finally {
    checking.value = false
  }
}

async function copyInitCommand(): Promise<void> {
  const ok = await copyText('python3.12 -B -m dataroost init')
  copied.value = ok
  if (ok) {
    ElMessage.success('已复制初始化命令')
    window.setTimeout(() => (copied.value = false), 1600)
  } else {
    ElMessage.warning('复制失败，请手动选择命令文本')
  }
}
</script>

<style scoped>
.login-page {
  position: relative;
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 24px;
  background:
    radial-gradient(900px 500px at 15% -10%, rgba(47, 91, 234, 0.16), transparent 60%),
    radial-gradient(700px 400px at 100% 110%, rgba(56, 189, 248, 0.14), transparent 60%),
    var(--dr-bg);
  overflow: hidden;
}

.login-glow {
  position: absolute;
  inset: 0;
  background-image:
    linear-gradient(rgba(148, 163, 184, 0.08) 1px, transparent 1px),
    linear-gradient(90deg, rgba(148, 163, 184, 0.08) 1px, transparent 1px);
  background-size: 44px 44px;
  mask-image: radial-gradient(ellipse at center, rgba(0, 0, 0, 0.65), transparent 72%);
  pointer-events: none;
}

.login-card {
  position: relative;
  width: min(420px, 100%);
  padding: 30px 30px 22px;
  border-radius: 18px;
  background: var(--dr-surface);
  border: 1px solid var(--dr-border);
  box-shadow: var(--dr-shadow-md);
}

.login-brand {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 24px;
}

.login-mark {
  display: grid;
  place-items: center;
  border-radius: 12px;
  box-shadow: 0 12px 26px -10px rgba(47, 91, 234, 0.65);
}

.login-brand h1 {
  margin: 0;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.login-brand p {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--dr-text-muted);
}

.login-form {
  display: flex;
  flex-direction: column;
}

.login-form :deep(.el-form-item__label) {
  font-weight: 500;
  color: var(--dr-text-secondary);
}

.submit-button {
  width: 100%;
  margin-top: 4px;
  height: 42px;
  font-weight: 600;
}

.form-error {
  margin-bottom: 14px;
}

.login-alert {
  margin-bottom: 18px;
}

.alert-text {
  margin: 4px 0 10px;
  line-height: 1.6;
}

.command-box {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  margin-bottom: 10px;
  border-radius: 8px;
  background: var(--dr-code-bg);
  color: var(--dr-code-fg);
  font-size: 12.5px;
  overflow-x: auto;
}

.login-foot {
  margin-top: 22px;
  padding-top: 14px;
  border-top: 1px solid var(--dr-border);
  text-align: center;
  font-size: 12px;
  color: var(--dr-text-muted);
}
</style>
