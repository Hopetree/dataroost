import type { HostedAppInfo } from '@/api/types'

const ACCENTS = ['#2f5bea', '#0f9f6e', '#d97706', '#7c3aed', '#db2777', '#0891b2', '#4f46e5', '#059669']
const ACCENT_RE = /^#[0-9a-f]{6}$/i

export function hostedAppAccent(app: Pick<HostedAppInfo, 'name' | 'accent'>): string {
  if (ACCENT_RE.test(app.accent)) return app.accent
  let hash = 0
  for (const char of app.name) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0
  }
  return ACCENTS[hash % ACCENTS.length] ?? ACCENTS[0]
}

export function hostedAppInitial(app: Pick<HostedAppInfo, 'title' | 'name'>): string {
  const source = app.title.trim() || app.name
  return source.slice(0, 1).toUpperCase()
}
