import { defineStore } from 'pinia'
import { ref } from 'vue'
import * as adminApi from '@/api/admin'
import { ApiError } from '@/api/http'
import type { SessionInfo } from '@/api/types'

export const useSessionStore = defineStore('session', () => {
  const authenticated = ref(false)
  const csrfToken = ref<string | null>(null)
  const expiresAt = ref<string | null>(null)
  const loaded = ref(false)
  const bootstrapError = ref<string | null>(null)

  function applySession(data: SessionInfo): void {
    authenticated.value = true
    csrfToken.value = data.csrf_token
    expiresAt.value = data.expires_at
    loaded.value = true
    bootstrapError.value = null
  }

  function clearSession(): void {
    authenticated.value = false
    csrfToken.value = null
    expiresAt.value = null
  }

  async function fetchSession(): Promise<boolean> {
    try {
      const data = await adminApi.getSession()
      applySession(data)
      return true
    } catch (error) {
      clearSession()
      loaded.value = true
      if (error instanceof ApiError && error.status === 401) {
        bootstrapError.value = null
        return false
      }
      if (error instanceof ApiError) {
        bootstrapError.value = error.code
      } else {
        bootstrapError.value = 'network_error'
      }
      return false
    }
  }

  async function login(password: string): Promise<void> {
    const data = await adminApi.login(password)
    applySession(data)
  }

  async function logout(): Promise<void> {
    try {
      await adminApi.logout()
    } finally {
      clearSession()
    }
  }

  return {
    authenticated,
    csrfToken,
    expiresAt,
    loaded,
    bootstrapError,
    fetchSession,
    login,
    logout,
    clearSession,
  }
})
