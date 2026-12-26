import { apiFetch } from './http'
import type {
  AiActionResponse,
  AiChatResponse,
  AiConversationDetail,
  AiConversationListParams,
  AiConversationListResponse,
  AiSettings,
} from './types'

export function getAiSettings(signal?: AbortSignal): Promise<{ settings: AiSettings }> {
  return apiFetch<{ settings: AiSettings }>('/api/admin/ai/settings', { signal })
}

export function updateAiSettings(input: {
  base_url: string
  api_key?: string
  models: string[]
  default_model: string
}): Promise<{ settings: AiSettings }> {
  return apiFetch<{ settings: AiSettings }>('/api/admin/ai/settings', {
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
