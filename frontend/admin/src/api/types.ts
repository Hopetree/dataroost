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
  last_change_at: string | null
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
    allowed_hosts: string[]
    cors_allowed_origins: string[]
    tls_enabled: boolean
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
