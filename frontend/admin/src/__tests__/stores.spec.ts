import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { ApiError } from '@/api/http'
import * as adminApi from '@/api/admin'
import { useBrandingStore } from '@/stores/branding'
import { useSessionStore } from '@/stores/session'
import { useUiStore, type ThemeMode } from '@/stores/ui'

vi.mock('@/api/admin', () => ({
  login: vi.fn(),
  getSession: vi.fn(),
  logout: vi.fn(),
  getOverview: vi.fn(),
  getSettings: vi.fn(),
  getBranding: vi.fn(),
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

  it('toggles sidebar and supports three theme modes (light / dark / system)', async () => {
    const ui = useUiStore()
    expect(ui.sidebarCollapsed).toBe(false)
    expect(ui.themeMode).toBe('system')
    expect(ui.resolvedTheme).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    expect(document.documentElement.dataset.themeMode).toBe('system')

    ui.toggleSidebar()
    await nextTick()
    expect(ui.sidebarCollapsed).toBe(true)
    expect(window.localStorage.getItem('dataroost.ui.sidebarCollapsed')).toBe('1')

    ui.setThemeMode('dark')
    await nextTick()
    expect(ui.themeMode).toBe('dark')
    expect(ui.resolvedTheme).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.documentElement.dataset.theme).toBe('dark')
    expect(document.documentElement.dataset.themeMode).toBe('dark')
    expect(window.localStorage.getItem('dataroost.ui.theme')).toBe('dark')

    ui.setThemeMode('light')
    await nextTick()
    expect(ui.resolvedTheme).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)
    expect(window.localStorage.getItem('dataroost.ui.theme')).toBe('light')

    ui.setThemeMode('system')
    await nextTick()
    expect(ui.resolvedTheme).toBe('light')
    expect(document.documentElement.dataset.themeMode).toBe('system')
    expect(window.localStorage.getItem('dataroost.ui.theme')).toBe('system')
  })

  it('follows prefers-color-scheme changes in system mode and honours explicit modes', async () => {
    const mediaState: { listener: ((event: { matches: boolean }) => void) | null } = {
      listener: null,
    }
    function emitMediaChange(matches: boolean): void {
      const listener = mediaState.listener
      if (listener) listener({ matches })
    }
    const mediaQuery = {
      matches: true,
      media: '(prefers-color-scheme: dark)',
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: (_type: string, listener: (event: { matches: boolean }) => void) => {
        mediaState.listener = listener
      },
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }
    vi.stubGlobal(
      'matchMedia',
      vi.fn(() => mediaQuery),
    )

    const ui = useUiStore()
    expect(ui.themeMode).toBe('system')
    expect(ui.resolvedTheme).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.documentElement.dataset.themeMode).toBe('system')

    // OS switches to light while in system mode.
    emitMediaChange(false)
    await nextTick()
    expect(ui.resolvedTheme).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)

    // Explicit light stays light even if the OS prefers dark later.
    ui.setThemeMode('light')
    emitMediaChange(true)
    await nextTick()
    expect(ui.resolvedTheme).toBe('light')
    expect(document.documentElement.classList.contains('dark')).toBe(false)

    // Explicit dark ignores OS preference too.
    ui.setThemeMode('dark')
    emitMediaChange(false)
    await nextTick()
    expect(ui.resolvedTheme).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)

    // Switching back to system immediately resolves from the latest OS preference.
    ui.setThemeMode('system')
    await nextTick()
    expect(ui.resolvedTheme).toBe('light')

    // Programmatic toggle flips to an explicit mode.
    ui.toggleTheme()
    await nextTick()
    expect(ui.themeMode).toBe('dark')
    expect(ui.resolvedTheme).toBe('dark')
  })

  it('reads persisted preferences on creation and falls back to system for invalid values', async () => {
    window.localStorage.setItem('dataroost.ui.sidebarCollapsed', '1')
    window.localStorage.setItem('dataroost.ui.theme', 'dark')
    const freshPinia = createPinia()
    setActivePinia(freshPinia)
    const ui = useUiStore()
    expect(ui.sidebarCollapsed).toBe(true)
    expect(ui.themeMode).toBe('dark')
    expect(ui.resolvedTheme).toBe('dark')
    expect(document.documentElement.classList.contains('dark')).toBe(true)

    window.localStorage.setItem('dataroost.ui.theme', 'neon')
    setActivePinia(createPinia())
    const fallback = useUiStore()
    expect(fallback.themeMode).toBe('system')
    await nextTick()
    expect(window.localStorage.getItem('dataroost.ui.theme')).toBe('system')
    const validModes: ThemeMode[] = ['light', 'dark', 'system']
    expect(validModes).toContain(fallback.themeMode)
  })
})

describe('branding store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('loads configured branding and trims values', async () => {
    vi.mocked(adminApi.getBranding).mockResolvedValue({
      name: '  Acme Data ',
      description: ' 团队数据中枢 ',
    })
    const store = useBrandingStore()
    expect(store.name).toBe('DataRoost')
    expect(store.description).toBe('本地数据中枢')
    expect(store.loaded).toBe(false)

    await store.load()
    expect(store.name).toBe('Acme Data')
    expect(store.description).toBe('团队数据中枢')
    expect(store.loaded).toBe(true)
  })

  it('keeps built-in defaults when branding endpoint fails', async () => {
    vi.mocked(adminApi.getBranding).mockRejectedValue(new ApiError(500, 'internal_error', 'boom'))
    const store = useBrandingStore()
    await store.load()
    expect(store.name).toBe('DataRoost')
    expect(store.description).toBe('本地数据中枢')
    expect(store.loaded).toBe(true)
  })
})
