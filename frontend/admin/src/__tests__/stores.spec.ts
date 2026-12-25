import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { ApiError } from '@/api/http'
import * as adminApi from '@/api/admin'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'

vi.mock('@/api/admin', () => ({
  login: vi.fn(),
  getSession: vi.fn(),
  logout: vi.fn(),
  getOverview: vi.fn(),
  getSettings: vi.fn(),
}))

const sessionPayload = {
  authenticated: true as const,
  csrf_token: 'csrf-abc',
  expires_at: '2026-12-26T08:00:00.000Z',
}

describe('session store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('stores session/CSRF in memory after login and clears on logout', async () => {
    vi.mocked(adminApi.login).mockResolvedValue(sessionPayload)
    vi.mocked(adminApi.logout).mockResolvedValue({ ok: true })
    const store = useSessionStore()
    expect(store.authenticated).toBe(false)
    expect(store.csrfToken).toBeNull()

    await store.login('password-123')
    expect(store.authenticated).toBe(true)
    expect(store.csrfToken).toBe('csrf-abc')
    expect(store.expiresAt).toBe(sessionPayload.expires_at)
    expect(store.loaded).toBe(true)
    expect(store.bootstrapError).toBeNull()

    await store.logout()
    expect(store.authenticated).toBe(false)
    expect(store.csrfToken).toBeNull()
  })

  it('clears local session even if the logout request fails', async () => {
    vi.mocked(adminApi.login).mockResolvedValue(sessionPayload)
    vi.mocked(adminApi.logout).mockRejectedValue(new ApiError(500, 'internal_error', 'boom'))
    const store = useSessionStore()
    await store.login('password-123')
    await expect(store.logout()).rejects.toBeInstanceOf(ApiError)
    expect(store.authenticated).toBe(false)
    expect(store.csrfToken).toBeNull()
  })

  it('fetchSession handles 401 as logged out without bootstrap error', async () => {
    vi.mocked(adminApi.getSession).mockRejectedValue(new ApiError(401, 'unauthorized', '未登录'))
    const store = useSessionStore()
    expect(await store.fetchSession()).toBe(false)
    expect(store.authenticated).toBe(false)
    expect(store.loaded).toBe(true)
    expect(store.bootstrapError).toBeNull()
  })

  it('fetchSession records not_initialized and network bootstrap errors', async () => {
    vi.mocked(adminApi.getSession).mockRejectedValueOnce(
      new ApiError(503, 'not_initialized', '请先初始化'),
    )
    const store = useSessionStore()
    expect(await store.fetchSession()).toBe(false)
    expect(store.bootstrapError).toBe('not_initialized')

    vi.mocked(adminApi.getSession).mockRejectedValueOnce(
      new ApiError(0, 'network_error', '无法连接'),
    )
    expect(await store.fetchSession()).toBe(false)
    expect(store.bootstrapError).toBe('network_error')

    vi.mocked(adminApi.getSession).mockResolvedValueOnce(sessionPayload)
    expect(await store.fetchSession()).toBe(true)
    expect(store.authenticated).toBe(true)
    expect(store.csrfToken).toBe('csrf-abc')
    expect(store.bootstrapError).toBeNull()
  })
})

describe('ui store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('toggles sidebar/theme and persists preferences to localStorage', async () => {
    const ui = useUiStore()
    expect(ui.sidebarCollapsed).toBe(false)
    expect(ui.theme).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)

    ui.toggleSidebar()
    ui.toggleTheme()
    await nextTick()
    expect(ui.sidebarCollapsed).toBe(true)
    expect(ui.theme).toBe('dark')
    expect(window.localStorage.getItem('dataroost.ui.sidebarCollapsed')).toBe('1')
    expect(window.localStorage.getItem('dataroost.ui.theme')).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })

  it('reads persisted preferences on creation', () => {
    window.localStorage.setItem('dataroost.ui.sidebarCollapsed', '1')
    window.localStorage.setItem('dataroost.ui.theme', 'dark')
    const freshPinia = createPinia()
    setActivePinia(freshPinia)
    const ui = useUiStore()
    expect(ui.sidebarCollapsed).toBe(true)
    expect(ui.theme).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
  })
})
