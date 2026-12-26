import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  cancelAiAction,
  confirmAiAction,
  deleteAiConversation,
  getAiConversation,
  getAiSettings,
  listAiConversations,
  sendAiChat,
  updateAiSettings,
} from '@/api/ai'
import { setCsrfProvider } from '@/api/http'

function ok(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  setCsrfProvider(() => null)
  vi.unstubAllGlobals()
})

describe('AI API module', () => {
  it('loads and updates model settings with CSRF header', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(ok({ settings: { configured: false } }))
      .mockResolvedValueOnce(ok({ settings: { configured: true } }))
    vi.stubGlobal('fetch', fetchMock)

    await getAiSettings()
    expect(fetchMock.mock.calls[0][0]).toBe('/api/admin/ai/settings')

    await updateAiSettings({
      base_url: 'http://127.0.0.1:8000/v1',
      api_key: 'secret',
      models: ['m1', 'm2'],
      default_model: 'm1',
    })
    const [url, init] = fetchMock.mock.calls[1]
    expect(url).toBe('/api/admin/ai/settings')
    expect(init.method).toBe('PUT')
    expect(init.headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(JSON.parse(init.body)).toEqual({
      base_url: 'http://127.0.0.1:8000/v1',
      api_key: 'secret',
      models: ['m1', 'm2'],
      default_model: 'm1',
    })
  })

  it('handles conversations, chat, confirm and cancel endpoints', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const fetchMock = vi.fn().mockImplementation(async () => ok({}))
    vi.stubGlobal('fetch', fetchMock)

    await listAiConversations()
    await getAiConversation('conv/1')
    await deleteAiConversation('conv/1')
    await sendAiChat({ conversation_id: null, message: '你好', model: 'm1' })
    await confirmAiAction('act_1')
    await cancelAiAction('act_1')

    const urls = fetchMock.mock.calls.map((call) => call[0])
    expect(urls).toEqual([
      '/api/admin/ai/conversations',
      '/api/admin/ai/conversations/conv%2F1',
      '/api/admin/ai/conversations/conv%2F1',
      '/api/admin/ai/chat',
      '/api/admin/ai/actions/act_1/confirm',
      '/api/admin/ai/actions/act_1/cancel',
    ])
    expect(fetchMock.mock.calls[2][1].method).toBe('DELETE')
    expect(fetchMock.mock.calls[2][1].headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(fetchMock.mock.calls[3][1].method).toBe('POST')
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({
      conversation_id: null,
      message: '你好',
      model: 'm1',
    })
    expect(fetchMock.mock.calls[4][1].method).toBe('POST')
    expect(fetchMock.mock.calls[4][1].headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(fetchMock.mock.calls[5][1].method).toBe('POST')
    expect(fetchMock.mock.calls[5][1].headers['X-CSRF-Token']).toBe('csrf-ai')
  })
})
