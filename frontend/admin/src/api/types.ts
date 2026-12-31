/**
 * Payloads are opaque JSON values for the admin console. Keeping this as
 * `unknown` avoids deep recursive type instantiation in Vue's reactivity types.
 */
export type JsonValue = unknown

export type CollectionMode = 'kv' | 'doc'

export interface CollectionInfo {
  name: string
  mode: CollectionMode
  schema_version: number
  created_at: string
  updated_at: string
}

export interface CollectionStats extends CollectionInfo {
  record_count: number
  tombstone_count: number
  data_bytes: number
  history_bytes: number
  size_bytes: number
  last_change_at: string | null
}

export type CollectionExportFormat = 'json' | 'ndjson'

export interface CollectionImportResult {
  collection: CollectionInfo
  format: CollectionExportFormat
  source_collection: {
    name: string
    mode: CollectionMode
    schema_version: number
  }
  created_collection: boolean
  total: number
  created: number
  updated: number
  unchanged: number
}

export interface AuditEntry {
  seq: number
  collection: string
  record_id: string
  rev: number
  op: 'put' | 'delete' | 'restore'
  actor: string
  created_at: string
}

export interface AuditListResponse {
  items: AuditEntry[]
  has_more: boolean
  next_before_seq: number | null
}

export interface RecordItem {
  collection: string
  id: string
  payload?: JsonValue
  rev: number
  seq: number
  deleted: boolean
  updated_at: string
  updated_by: string
}

export interface RecordSummary {
  collection: string
  id: string
  rev: number
  seq: number
  deleted: boolean
  updated_at: string
  updated_by: string
}

export interface RecordListResponse {
  items: RecordSummary[]
  total: number
  offset: number
  limit: number
}

export type VersionOp = 'put' | 'delete' | 'restore'

export interface VersionMeta {
  collection: string
  id: string
  rev: number
  deleted: boolean
  op: VersionOp
  updated_at: string
  updated_by: string
  payload_bytes: number
}

export interface VersionDetail {
  collection: string
  id: string
  rev: number
  payload: JsonValue
  deleted: boolean
  op: VersionOp
  updated_at: string
  updated_by: string
}

export interface ClientInfo {
  id: string
  name: string
  kind: 'extension' | 'app' | 'other'
  token_hint: string
  collections: string[] | null
  created_at: string
  revoked_at: string | null
  last_seen_at: string | null
  expires_at: string | null
}

export interface BackupInfo {
  filename: string
  kind: 'dataroost' | 'pre-migrate' | 'pre-restore'
  size: number
  created_at: string
}

export interface OverviewData {
  version: string
  server_version: string
  protocol_version: number
  database_size_bytes: number
  database_file_size_bytes: number
  database_wal_size_bytes: number
  collections_count: number
  records_count: number
  tombstones_count: number
  clients_count: number
  clients_total: number
  head: number
  tombstone_watermark: number
  backups_count: number
  latest_backup: BackupInfo | null
  uptime_seconds: number
  started_at: string
  initialized_at: string
  instance_id: string
}

export interface HostedAppInfo {
  name: string
  title: string
  description: string
  category: string
  tags: string[]
  icon: string
  accent: string
  badge: string
  featured: boolean
  order: number
  url: string
  updated_at: string
  metadata_error: string | null
}

export interface HostedAppListResponse {
  apps: HostedAppInfo[]
  apps_origin: string
}

export interface HostedAppMetadata {
  title?: string
  description?: string
  category?: string
  tags?: string[]
  icon?: string
  accent?: string
  badge?: string
  featured?: boolean
  order?: number
}

export interface BrandingInfo {
  name: string
  description: string
}

export interface SettingsData {
  branding: BrandingInfo
  server: {
    host: string
    port: number
    apps_port: number
    apps_public_url: string | null
    allowed_hosts: string[]
    cors_allowed_origins: string[]
    tls_enabled: boolean
  }
  ai: {
    tls_verify: boolean
    ca_file: string | null
    ssl_verify_enabled: boolean
  }
  paths: {
    data_dir: string
    database: string
    backups_dir: string
    apps_dir: string
    logs_dir: string
  }
  limits: {
    max_payload_bytes: number
    max_request_bytes: number
    max_app_upload_bytes: number
    max_import_bytes: number
    max_batch_items: number
    pull_page_size: number
    pull_page_size_max: number
    admin_page_size: number
    admin_page_size_max: number
    json_max_depth: number
  }
  retention: {
    versions_per_record: number
    version_retention_days: number
    tombstone_retention_days: number
    mutation_retention_days: number
    change_log_retention_days: number
    backup_keep: number
    maintenance_interval_hours: number
  }
  auth: {
    admin_session_ttl_hours: number
  }
}

export interface SessionInfo {
  authenticated: true
  csrf_token: string
  expires_at: string
}

export type MutationStatus =
  | 'applied'
  | 'superseded'
  | 'conflict'
  | 'deleted_conflict'
  | 'noop'
  | 'error'

export interface WriteResult {
  mutation_id: string
  status: MutationStatus
  replayed: boolean
  collection: string
  id: string
  rev: number | null
  seq: number | null
  record: RecordItem | null
}

export interface ErrorEnvelope {
  error: {
    code: string
    message: string
    details: Record<string, unknown>
  }
  current?: RecordItem | null
}

export interface AiSettings {
  configured: boolean
  base_url: string
  api_key_configured: boolean
  api_key_masked: string
  models: string[]
  default_model: string
  updated_at: string | null
}

export interface AiTlsInfo {
  verify: boolean
  tls_verify: boolean
  ca_file: string | null
}

export interface AiConversation {
  id: string
  title: string
  model: string
  created_at: string
  updated_at: string
  message_count?: number
  pending_count?: number
}

export interface AiConversationListParams {
  page?: number
  page_size?: number
  q?: string
  model?: string
  date_field?: 'created' | 'updated'
  date_from?: string
  date_to?: string
  pending?: boolean
}

export interface AiConversationListResponse {
  conversations: AiConversation[]
  total: number
  page: number
  page_size: number
  pages: number
  models: string[]
}

export interface AiErrorPayload {
  code?: string
  message?: string
  details?: Record<string, unknown>
}

export type AiToolStepStatus = 'success' | 'error' | 'pending_confirmation'

export interface AiToolStep {
  id: string
  round?: number
  tool_name: string
  summary: string
  arguments_preview?: string | null
  status: AiToolStepStatus
  duration_ms?: number
  result_preview?: string | null
  error?: AiErrorPayload | null
}

export type AiProcessStepStatus = AiToolStepStatus | 'running'

export interface AiProcessStep {
  id: string
  kind: 'model' | 'tool'
  round?: number
  tool_name?: string
  summary: string
  arguments_preview?: string | null
  status: AiProcessStepStatus
  duration_ms?: number | null
  result_preview?: string | null
  error?: AiErrorPayload | null
  started_at_ms?: number
}

export interface AiMessage {
  id: string
  conversation_id: string
  role: 'user' | 'assistant'
  content: string
  model: string | null
  created_at: string
  meta?: {
    pending_action_ids?: string[]
    tool_steps?: AiToolStep[]
    duration_ms?: number
  } & Record<string, unknown>
}

export type AiActionStatus = 'pending' | 'executed' | 'cancelled' | 'failed'

export interface AiPendingAction {
  id: string
  conversation_id: string
  tool_name: string
  arguments: Record<string, unknown>
  summary: string
  status: AiActionStatus
  result: unknown
  error: AiErrorPayload | null
  created_at: string
  resolved_at: string | null
}

export interface AiConversationDetail {
  conversation: AiConversation
  messages: AiMessage[]
  pending_actions: AiPendingAction[]
}

export interface AiChatResponse {
  conversation: AiConversation
  model: string
  user_message: AiMessage
  assistant_message: AiMessage
  pending_actions: AiPendingAction[]
}

export interface AiChatStreamStartedEvent {
  type: 'started'
  conversation_id: string
  model: string
  user_message: AiMessage
}

export interface AiChatStreamModelStartEvent {
  type: 'model_start'
  round: number
  model?: string
  ts?: string
}

export interface AiChatStreamModelEndEvent {
  type: 'model_end'
  round: number
  model?: string
  duration_ms: number
  tool_call_count?: number
  ts?: string
}

export interface AiChatStreamToolStartEvent {
  type: 'tool_start'
  round: number
  id: string
  tool_name: string
  summary: string
  arguments_preview?: string | null
  ts?: string
}

export interface AiChatStreamToolEndEvent extends AiToolStep {
  type: 'tool_end'
  ts?: string
}

export interface AiChatStreamDoneEvent {
  type: 'done'
  result: AiChatResponse
}

export interface AiChatStreamErrorEvent {
  type: 'error'
  error: {
    code: string
    message: string
    details?: Record<string, unknown>
    status?: number
  }
}

export interface AiChatStreamHeartbeatEvent {
  type: 'heartbeat'
  ts?: string
  elapsed_ms?: number
}

export type AiChatStreamEvent =
  | AiChatStreamStartedEvent
  | AiChatStreamModelStartEvent
  | AiChatStreamModelEndEvent
  | AiChatStreamToolStartEvent
  | AiChatStreamToolEndEvent
  | AiChatStreamDoneEvent
  | AiChatStreamErrorEvent
  | AiChatStreamHeartbeatEvent

export interface AiActionResponse {
  action: AiPendingAction
  result?: unknown
  token?: string
}

export interface AiPrompt {
  id: string
  title: string
  content: string
  enabled: boolean
  created_at: string
  updated_at: string
}
