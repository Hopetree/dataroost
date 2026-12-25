import { describe, expect, it } from 'vitest'
import { formatBytes, formatDateTime, formatDays, formatDuration, formatNumber } from '@/utils/format'

describe('format helpers', () => {
  it('formats byte sizes with binary units', () => {
    expect(formatBytes(0)).toBe('0 B')
    expect(formatBytes(512)).toBe('512 B')
    expect(formatBytes(1024)).toBe('1.00 KiB')
    expect(formatBytes(1536)).toBe('1.50 KiB')
    expect(formatBytes(10 * 1024 * 1024)).toBe('10.0 MiB')
    expect(formatBytes(150 * 1024 * 1024)).toBe('150 MiB')
    expect(formatBytes(null)).toBe('—')
    expect(formatBytes(Number.NaN)).toBe('—')
  })

  it('formats numbers with Chinese locale grouping', () => {
    expect(formatNumber(1234567)).toBe('1,234,567')
    expect(formatNumber(0)).toBe('0')
    expect(formatNumber(undefined)).toBe('—')
  })

  it('formats ISO timestamps into local date/time text', () => {
    const value = '2026-12-25T08:00:00.000Z'
    const rendered = formatDateTime(value)
    const date = new Date(value)
    const pad = (n: number) => String(n).padStart(2, '0')
    expect(rendered).toBe(
      `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`,
    )
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('2026-12-25T08:00:00.000Z')).not.toBe('—')
    expect(formatDateTime('not-a-date')).toBe('not-a-date')
  })

  it('formats durations and days for humans', () => {
    expect(formatDuration(45)).toBe('45 秒')
    expect(formatDuration(125)).toBe('2 分 5 秒')
    expect(formatDuration(3 * 3600 + 4 * 60)).toBe('3 小时 4 分')
    expect(formatDuration(2 * 86400 + 5 * 3600)).toBe('2 天 5 小时')
    expect(formatDuration(-1)).toBe('—')
    expect(formatDays(90)).toBe('90 天')
    expect(formatDays(365)).toBe('365 天（1 年）')
  })
})
