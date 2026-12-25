import { defineStore } from 'pinia'
import { computed, ref, watch } from 'vue'

export type ThemeMode = 'light' | 'dark' | 'system'
export type ResolvedTheme = 'light' | 'dark'

const SIDEBAR_KEY = 'dataroost.ui.sidebarCollapsed'
const THEME_KEY = 'dataroost.ui.theme'

function readStorage(key: string): string | null {
  try {
    return window.localStorage.getItem(key)
  } catch {
    return null
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value)
  } catch {
    // UI preferences are best-effort only.
  }
}

function isThemeMode(value: string | null): value is ThemeMode {
  return value === 'light' || value === 'dark' || value === 'system'
}

function readStoredTheme(): ThemeMode {
  const stored = readStorage(THEME_KEY)
  // 'light' | 'dark' from older versions remain valid; otherwise follow system by default.
  return isThemeMode(stored) ? stored : 'system'
}

function queryPrefersDark(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false
  return window.matchMedia('(prefers-color-scheme: dark)').matches
}

export const useUiStore = defineStore('ui', () => {
  const sidebarCollapsed = ref(readStorage(SIDEBAR_KEY) === '1')
  const themeMode = ref<ThemeMode>(readStoredTheme())
  const prefersDark = ref(queryPrefersDark())

  const resolvedTheme = computed<ResolvedTheme>(() => {
    if (themeMode.value === 'system') return prefersDark.value ? 'dark' : 'light'
    return themeMode.value
  })

  function applyTheme(): void {
    const resolved = resolvedTheme.value
    document.documentElement.classList.toggle('dark', resolved === 'dark')
    document.documentElement.dataset.theme = resolved
    document.documentElement.dataset.themeMode = themeMode.value
  }

  function toggleSidebar(): void {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  function setThemeMode(mode: ThemeMode): void {
    themeMode.value = mode
  }

  // Kept for callers that just want to flip between light and dark explicitly.
  function toggleTheme(): void {
    setThemeMode(resolvedTheme.value === 'dark' ? 'light' : 'dark')
  }

  // Follow OS/browser preference changes while in "system" mode.
  if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    prefersDark.value = media.matches
    const onMediaChange = (event: MediaQueryListEvent): void => {
      prefersDark.value = event.matches
    }
    if (typeof media.addEventListener === 'function') {
      media.addEventListener('change', onMediaChange)
    } else if (typeof media.addListener === 'function') {
      media.addListener(onMediaChange)
    }
  }

  watch(sidebarCollapsed, (value) => writeStorage(SIDEBAR_KEY, value ? '1' : '0'))
  watch(
    themeMode,
    (value) => {
      writeStorage(THEME_KEY, value)
    },
    { immediate: true },
  )
  watch(
    [themeMode, resolvedTheme],
    () => applyTheme(),
    { immediate: true },
  )

  return {
    sidebarCollapsed,
    themeMode,
    resolvedTheme,
    toggleSidebar,
    setThemeMode,
    toggleTheme,
    applyTheme,
  }
})
