import { apiFetch } from './http'
import type {
  AiActionResponse,
  AiChatResponse,
  AiConversation,
  AiConversationDetail,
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
  signal?: AbortSignal,
): Promise<{ conversations: AiConversation[] }> {
  return apiFetch<{ conversations: AiConversation[] }>('/api/admin/ai/conversations', { signal })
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
