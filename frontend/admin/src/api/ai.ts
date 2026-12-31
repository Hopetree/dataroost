import { ApiError, apiFetch, apiFetchStreaming } from './http'
import type {
  AiActionResponse,
  AiChatResponse,
  AiChatStreamEvent,
  AiConversationDetail,
  AiConversationListParams,
  AiConversationListResponse,
  AiPrompt,
  AiSettings,
  AiTlsInfo,
} from './types'

export interface AiSettingsResponse {
  settings: AiSettings
  tls: AiTlsInfo
}

export function getAiSettings(signal?: AbortSignal): Promise<AiSettingsResponse> {
  return apiFetch<AiSettingsResponse>('/api/admin/ai/settings', { signal })
}

export function updateAiSettings(input: {
  base_url: string
  api_key?: string
  models: string[]
  default_model: string
}): Promise<AiSettingsResponse> {
  return apiFetch<AiSettingsResponse>('/api/admin/ai/settings', {
    method: 'PUT',
    body: input,
  })
}

export function listAiConversations(
  params: AiConversationListParams = {},
  signal?: AbortSignal,
): Promise<AiConversationListResponse> {
  return apiFetch<AiConversationListResponse>('/api/admin/ai/conversations', {
    query: {
      page: params.page,
      page_size: params.page_size,
      q: params.q,
      model: params.model,
      date_field: params.date_field,
      date_from: params.date_from,
      date_to: params.date_to,
      pending: params.pending === undefined ? undefined : params.pending ? 'true' : 'false',
    },
    signal,
  })
}

export function getAiConversation(
  id: string,
  signal?: AbortSignal,
): Promise<AiConversationDetail> {
  return apiFetch<AiConversationDetail>(
    `/api/admin/ai/conversations/${encodeURIComponent(id)}`,
    { signal },
  )
}

export function deleteAiConversation(id: string): Promise<{ ok: boolean; conversation_id: string }> {
  return apiFetch<{ ok: boolean; conversation_id: string }>(
    `/api/admin/ai/conversations/${encodeURIComponent(id)}`,
    { method: 'DELETE' },
  )
}

export function batchDeleteAiConversations(ids: string[]): Promise<{ ok: boolean; deleted: number }> {
  return apiFetch<{ ok: boolean; deleted: number }>('/api/admin/ai/conversations/batch-delete', {
    method: 'POST',
    body: { ids },
  })
}

export function listAiPrompts(
  params: { enabled?: boolean } = {},
  signal?: AbortSignal,
): Promise<{ prompts: AiPrompt[] }> {
  return apiFetch<{ prompts: AiPrompt[] }>('/api/admin/ai/prompts', {
    query: {
      enabled: params.enabled === undefined ? undefined : params.enabled ? 'true' : 'false',
    },
    signal,
  })
}

export function createAiPrompt(input: {
  title: string
  content: string
  enabled: boolean
}): Promise<{ prompt: AiPrompt }> {
  return apiFetch<{ prompt: AiPrompt }>('/api/admin/ai/prompts', {
    method: 'POST',
    body: input,
  })
}

export function updateAiPrompt(
  id: string,
  input: { title?: string; content?: string; enabled?: boolean },
): Promise<{ prompt: AiPrompt }> {
  return apiFetch<{ prompt: AiPrompt }>(`/api/admin/ai/prompts/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: input,
  })
}

export function deleteAiPrompt(id: string): Promise<{ ok: boolean; prompt_id: string }> {
  return apiFetch<{ ok: boolean; prompt_id: string }>(
    `/api/admin/ai/prompts/${encodeURIComponent(id)}`,
    { method: 'DELETE' },
  )
}

export function sendAiChat(input: {
  conversation_id?: string | null
  message: string
  model?: string
}): Promise<AiChatResponse> {
  return apiFetch<AiChatResponse>('/api/admin/ai/chat', {
    method: 'POST',
    body: input,
  })
}

export async function sendAiChatStream(
  input: {
    conversation_id?: string | null
    message: string
    model?: string
  },
  options: {
    signal?: AbortSignal
    onEvent?: (event: AiChatStreamEvent) => void
  } = {},
): Promise<AiChatResponse> {
  const response = await apiFetchStreaming('/api/admin/ai/chat/stream', {
    method: 'POST',
    body: input,
    accept: 'application/x-ndjson',
    signal: options.signal,
  })
  if (!response.body) {
    throw new ApiError(0, 'stream_error', '服务未返回流式响应')
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result: AiChatResponse | null = null

  const handleLine = (line: string): void => {
    const trimmed = line.trim()
    if (!trimmed) return
    let event: AiChatStreamEvent
    try {
      event = JSON.parse(trimmed) as AiChatStreamEvent
    } catch {
      throw new ApiError(0, 'stream_error', 'AI 流式响应格式异常')
    }
    options.onEvent?.(event)
    if (event.type === 'done') {
      result = event.result
    } else if (event.type === 'error') {
      throw new ApiError(
        event.error.status ?? 0,
        event.error.code,
        event.error.message,
        event.error.details ?? {},
      )
    }
  }

  try {
    while (true) {
      const { value, done } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let newlineIndex = buffer.indexOf('\n')
      while (newlineIndex >= 0) {
        const line = buffer.slice(0, newlineIndex)
        buffer = buffer.slice(newlineIndex + 1)
        handleLine(line)
        newlineIndex = buffer.indexOf('\n')
      }
    }
    buffer += decoder.decode()
    if (buffer.trim()) handleLine(buffer)
  } catch (error) {
    await reader.cancel().catch(() => undefined)
    throw error
  } finally {
    reader.releaseLock()
  }

  if (!result) {
    throw new ApiError(0, 'stream_error', 'AI 流式响应未返回最终结果')
  }
  return result
}

export function confirmAiAction(id: string): Promise<AiActionResponse> {
  return apiFetch<AiActionResponse>(`/api/admin/ai/actions/${encodeURIComponent(id)}/confirm`, {
    method: 'POST',
  })
}

export function cancelAiAction(id: string): Promise<AiActionResponse> {
  return apiFetch<AiActionResponse>(`/api/admin/ai/actions/${encodeURIComponent(id)}/cancel`, {
    method: 'POST',
  })
}
