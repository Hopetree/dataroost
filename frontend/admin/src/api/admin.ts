import { apiFetch } from './http'
import type { BrandingInfo, OverviewData, SessionInfo, SettingsData } from './types'

export function getBranding(signal?: AbortSignal): Promise<BrandingInfo> {
  return apiFetch<BrandingInfo>('/api/branding', { signal })
}

export function login(password: string): Promise<SessionInfo> {
  return apiFetch<SessionInfo>('/api/admin/login', {
    method: 'POST',
    body: { password },
  })
}

export function getSession(): Promise<SessionInfo> {
  return apiFetch<SessionInfo>('/api/admin/session')
}

export function logout(): Promise<{ ok: boolean }> {
  return apiFetch<{ ok: boolean }>('/api/admin/logout', { method: 'POST' })
}

export function changePassword(input: {
  current_password: string
  new_password: string
}): Promise<{ ok: boolean }> {
  return apiFetch<{ ok: boolean }>('/api/admin/password', {
    method: 'POST',
    body: input,
  })
}

export function getOverview(signal?: AbortSignal): Promise<OverviewData> {
  return apiFetch<OverviewData>('/api/admin/overview', { signal })
}

export function getSettings(signal?: AbortSignal): Promise<{ settings: SettingsData }> {
  return apiFetch<{ settings: SettingsData }>('/api/admin/settings', { signal })
}
