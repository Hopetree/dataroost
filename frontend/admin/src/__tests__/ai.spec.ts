import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  batchDeleteAiConversations,
  cancelAiAction,
  confirmAiAction,
  createAiPrompt,
  deleteAiConversation,
  deleteAiPrompt,
  getAiConversation,
  getAiSettings,
  listAiConversations,
  listAiPrompts,
  sendAiChat,
  sendAiChatStream,
  updateAiPrompt,
  updateAiSettings,
} from '@/api/ai'
import { ApiError, setCsrfProvider } from '@/api/http'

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

  it('passes conversation filter params and batch deletes conversations', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const fetchMock = vi.fn().mockImplementation(async () => ok({ conversations: [], total: 0 }))
    vi.stubGlobal('fetch', fetchMock)

    await listAiConversations({
      page: 2,
      page_size: 50,
      q: 'alpha',
      model: 'm1',
      date_field: 'created',
      date_from: '2026-12-01T00:00:00.000Z',
      date_to: '2026-12-31T23:59:59.999Z',
      pending: true,
    })
    const url = fetchMock.mock.calls[0][0] as string
    expect(url).toContain('/api/admin/ai/conversations?')
    const query = new URLSearchParams(url.split('?')[1])
    expect(query.get('page')).toBe('2')
    expect(query.get('page_size')).toBe('50')
    expect(query.get('q')).toBe('alpha')
    expect(query.get('model')).toBe('m1')
    expect(query.get('date_field')).toBe('created')
    expect(query.get('date_from')).toBe('2026-12-01T00:00:00.000Z')
    expect(query.get('date_to')).toBe('2026-12-31T23:59:59.999Z')
    expect(query.get('pending')).toBe('true')

    await batchDeleteAiConversations(['conv_1', 'conv_2'])
    const [batchUrl, batchInit] = fetchMock.mock.calls[1]
    expect(batchUrl).toBe('/api/admin/ai/conversations/batch-delete')
    expect(batchInit.method).toBe('POST')
    expect(batchInit.headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(JSON.parse(batchInit.body)).toEqual({ ids: ['conv_1', 'conv_2'] })
  })

  it('streams AI chat progress events, handles chunk boundaries and returns the final result', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const startedMessage = {
      id: 'msg_user',
      conversation_id: 'conv_1',
      role: 'user',
      content: '查看集合',
      model: 'm1',
      created_at: '2026-12-27T00:00:00.000Z',
    }
    const assistantMessage = {
      id: 'msg_ai',
      conversation_id: 'conv_1',
      role: 'assistant',
      content: '集合列表如下',
      model: 'm1',
      created_at: '2026-12-27T00:00:01.000Z',
      meta: {
        tool_steps: [
          {
            id: 'r1-0-call_0',
            round: 1,
            tool_name: 'list_collections',
            summary: '列出全部集合',
            arguments_preview: '{}',
            status: 'success',
            duration_ms: 2,
            result_preview: '{"collections":[]}',
            error: null,
          },
        ],
        duration_ms: 25,
      },
    }
    const eventList = [
      {
        type: 'started',
        conversation_id: 'conv_1',
        model: 'm1',
        user_message: startedMessage,
      },
      { type: 'model_start', round: 1, model: 'm1' },
      {
        type: 'model_end',
        round: 1,
        model: 'm1',
        duration_ms: 12,
        tool_call_count: 1,
      },
      {
        type: 'tool_start',
        round: 1,
        id: 'r1-0-call_0',
        tool_name: 'list_collections',
        summary: '列出全部集合',
        arguments_preview: '{}',
      },
      {
        type: 'tool_end',
        round: 1,
        id: 'r1-0-call_0',
        tool_name: 'list_collections',
        summary: '列出全部集合',
        arguments_preview: '{}',
        status: 'success',
        duration_ms: 2,
        result_preview: '{"collections":[]}',
        error: null,
      },
      {
        type: 'done',
        result: {
          conversation: {
            id: 'conv_1',
            title: '查看集合',
            model: 'm1',
            created_at: '2026-12-27T00:00:00.000Z',
            updated_at: '2026-12-27T00:00:01.000Z',
          },
          model: 'm1',
          user_message: startedMessage,
          assistant_message: assistantMessage,
          pending_actions: [],
        },
      },
    ]
    const ndjson = `${eventList.map((event) => JSON.stringify(event)).join('\n')}\n`
    const encoder = new TextEncoder()
    const parts = [ndjson.slice(0, 23), ndjson.slice(23, 160), ndjson.slice(160)]
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const part of parts) controller.enqueue(encoder.encode(part))
        controller.close()
      },
    })
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'application/x-ndjson; charset=utf-8' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    const received: string[] = []
    const result = await sendAiChatStream(
      { conversation_id: null, message: '查看集合', model: 'm1' },
      { onEvent: (event) => received.push(event.type) },
    )

    expect(fetchMock.mock.calls[0][0]).toBe('/api/admin/ai/chat/stream')
    const init = fetchMock.mock.calls[0][1]
    expect(init.method).toBe('POST')
    expect(init.headers.Accept).toBe('application/x-ndjson')
    expect(init.headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(JSON.parse(init.body)).toEqual({
      conversation_id: null,
      message: '查看集合',
      model: 'm1',
    })
    expect(received).toEqual(eventList.map((event) => event.type))
    expect(result.conversation.id).toBe('conv_1')
    expect(result.assistant_message.meta?.tool_steps).toHaveLength(1)
  })

  it('turns streaming error events and HTTP errors into ApiError', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const started = JSON.stringify({
      type: 'started',
      conversation_id: 'conv_1',
      model: 'm1',
      user_message: {
        id: 'msg_user',
        conversation_id: 'conv_1',
        role: 'user',
        content: 'hi',
        model: 'm1',
        created_at: '2026-12-27T00:00:00.000Z',
      },
    })
    const errorEvent = JSON.stringify({
      type: 'error',
      error: {
        code: 'ai_upstream_error',
        message: '模型接口请求失败',
        details: { reason: 'timeout' },
        status: 502,
      },
    })
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(`${started}\n${errorEvent}\n`, {
          status: 200,
          headers: { 'Content-Type': 'application/x-ndjson' },
        }),
      )
      .mockResolvedValueOnce(
        ok(
          {
            error: {
              code: 'ai_not_configured',
              message: '尚未配置 AI 模型渠道',
              details: {},
            },
          },
          400,
        ),
      )
    vi.stubGlobal('fetch', fetchMock)

    const eventError = (await sendAiChatStream({ message: 'hi' }).catch(
      (error) => error,
    )) as ApiError
    expect(eventError).toBeInstanceOf(ApiError)
    expect(eventError.status).toBe(502)
    expect(eventError.code).toBe('ai_upstream_error')
    expect(eventError.message).toBe('模型接口请求失败')
    expect(eventError.details).toEqual({ reason: 'timeout' })

    const httpError = (await sendAiChatStream({ message: 'hi' }).catch(
      (error) => error,
    )) as ApiError
    expect(httpError).toBeInstanceOf(ApiError)
    expect(httpError.status).toBe(400)
    expect(httpError.code).toBe('ai_not_configured')
    expect(httpError.message).toBe('尚未配置 AI 模型渠道')
  })

  it('manages reusable prompts with enabled filter and CSRF', async () => {
    setCsrfProvider(() => 'csrf-ai')
    const fetchMock = vi.fn().mockImplementation(async () => ok({ prompts: [], prompt: {} }))
    vi.stubGlobal('fetch', fetchMock)

    await listAiPrompts()
    await listAiPrompts({ enabled: true })
    await createAiPrompt({ title: '数据汇总', content: '请汇总平台数据', enabled: true })
    await updateAiPrompt('prm/1', { title: '新标题', enabled: false })
    await deleteAiPrompt('prm/1')

    expect(fetchMock.mock.calls[0][0]).toBe('/api/admin/ai/prompts')
    expect(fetchMock.mock.calls[1][0]).toBe('/api/admin/ai/prompts?enabled=true')
    expect(fetchMock.mock.calls[2][1].method).toBe('POST')
    expect(fetchMock.mock.calls[2][1].headers['X-CSRF-Token']).toBe('csrf-ai')
    expect(JSON.parse(fetchMock.mock.calls[2][1].body)).toEqual({
      title: '数据汇总',
      content: '请汇总平台数据',
      enabled: true,
    })
    expect(fetchMock.mock.calls[3][0]).toBe('/api/admin/ai/prompts/prm%2F1')
    expect(fetchMock.mock.calls[3][1].method).toBe('PATCH')
    expect(JSON.parse(fetchMock.mock.calls[3][1].body)).toEqual({
      title: '新标题',
      enabled: false,
    })
    expect(fetchMock.mock.calls[4][0]).toBe('/api/admin/ai/prompts/prm%2F1')
    expect(fetchMock.mock.calls[4][1].method).toBe('DELETE')
    expect(fetchMock.mock.calls[4][1].headers['X-CSRF-Token']).toBe('csrf-ai')
  })
})
