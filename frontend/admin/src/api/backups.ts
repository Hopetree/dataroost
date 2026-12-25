import { apiFetch } from './http'
import type { BackupInfo } from './types'

export function listBackups(signal?: AbortSignal): Promise<{ backups: BackupInfo[] }> {
  return apiFetch<{ backups: BackupInfo[] }>('/api/admin/backups', { signal })
}

export function createBackup(): Promise<{ backup: BackupInfo }> {
  return apiFetch<{ backup: BackupInfo }>('/api/admin/backups', { method: 'POST' })
}

export function backupDownloadUrl(filename: string): string {
  return `/api/admin/backups/${encodeURIComponent(filename)}`
}
