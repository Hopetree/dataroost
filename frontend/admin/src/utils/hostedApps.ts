import type { HostedAppInfo } from '@/api/types'

export const HOSTED_APP_ACCENT_PALETTE = [
  '#2f5bea',
  '#2563eb',
  '#4f46e5',
  '#7c3aed',
  '#9333ea',
  '#c026d3',
  '#db2777',
  '#e11d48',
  '#dc2626',
  '#ea580c',
  '#d97706',
  '#ca8a04',
  '#65a30d',
  '#16a34a',
  '#059669',
  '#0f9f6e',
  '#0d9488',
  '#0891b2',
  '#0284c7',
  '#a53e2f',
]
const ACCENT_RE = /^#[0-9a-f]{6}$/i

export function hostedAppAccent(app: Pick<HostedAppInfo, 'name' | 'accent'>): string {
  if (ACCENT_RE.test(app.accent)) return app.accent
  let hash = 0
  for (const char of app.name) {
    hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0
  }
  return (
    HOSTED_APP_ACCENT_PALETTE[hash % HOSTED_APP_ACCENT_PALETTE.length] ??
    HOSTED_APP_ACCENT_PALETTE[0]
  )
}

export function hostedAppInitial(app: Pick<HostedAppInfo, 'title' | 'name'>): string {
  const source = app.title.trim() || app.name
  return source.slice(0, 1).toUpperCase()
}

export function hostedAppHref(
  app: Pick<HostedAppInfo, 'url'>,
  appsOrigin: string | null | undefined,
): string {
  const base = appsOrigin || window.location.origin
  try {
    return new URL(app.url, base).toString()
  } catch {
    return app.url
  }
}
