import { defineStore } from 'pinia'
import { ref, watch } from 'vue'

type Theme = 'light' | 'dark'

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

function initialTheme(): Theme {
  const stored = readStorage(THEME_KEY)
  if (stored === 'light' || stored === 'dark') return stored
  if (typeof window.matchMedia === 'function' && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    return 'dark'
  }
  return 'light'
}

export const useUiStore = defineStore('ui', () => {
  const sidebarCollapsed = ref(readStorage(SIDEBAR_KEY) === '1')
  const theme = ref<Theme>(initialTheme())

  function applyTheme(): void {
    document.documentElement.classList.toggle('dark', theme.value === 'dark')
    document.documentElement.dataset.theme = theme.value
  }

  function toggleSidebar(): void {
    sidebarCollapsed.value = !sidebarCollapsed.value
  }

  function toggleTheme(): void {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
  }

  watch(sidebarCollapsed, (value) => writeStorage(SIDEBAR_KEY, value ? '1' : '0'))
  watch(
    theme,
    (value) => {
      writeStorage(THEME_KEY, value)
      applyTheme()
    },
    { immediate: true },
  )

  return { sidebarCollapsed, theme, toggleSidebar, toggleTheme, applyTheme }
})
