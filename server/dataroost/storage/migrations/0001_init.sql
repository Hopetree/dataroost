-- dataroost initial schema (schema version 1)
-- All timestamps are UTC ISO-8601 strings with millisecond precision (e.g. 2026-12-25T08:00:00.000Z).

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE collections (
    name           TEXT PRIMARY KEY,
    mode           TEXT NOT NULL CHECK (mode IN ('kv', 'doc')),
    schema_version INTEGER NOT NULL DEFAULT 1 CHECK (schema_version >= 0),
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE records (
    collection TEXT NOT NULL REFERENCES collections(name) ON DELETE RESTRICT,
    id         TEXT NOT NULL,
    payload    TEXT,
    rev        INTEGER NOT NULL CHECK (rev >= 1),
    seq        INTEGER NOT NULL,
    deleted    INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1)),
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    PRIMARY KEY (collection, id)
);

CREATE INDEX idx_records_collection_seq ON records (collection, seq);
CREATE INDEX idx_records_collection_deleted ON records (collection, deleted);

CREATE TABLE change_log (
    seq        INTEGER PRIMARY KEY AUTOINCREMENT,
    collection TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    rev        INTEGER NOT NULL,
    op         TEXT NOT NULL CHECK (op IN ('put', 'delete', 'restore')),
    actor      TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX idx_change_log_created_at ON change_log (created_at);

CREATE TABLE record_versions (
    collection TEXT NOT NULL,
    record_id  TEXT NOT NULL,
    rev        INTEGER NOT NULL,
    payload    TEXT,
    deleted    INTEGER NOT NULL CHECK (deleted IN (0, 1)),
    op         TEXT NOT NULL CHECK (op IN ('put', 'delete', 'restore')),
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL,
    PRIMARY KEY (collection, record_id, rev)
);

CREATE INDEX idx_record_versions_updated_at ON record_versions (updated_at);

CREATE TABLE clients (
    id               TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('extension', 'app', 'other')),
    token_hash       TEXT NOT NULL UNIQUE,
    token_hint       TEXT NOT NULL,
    collections_json TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    revoked_at       TEXT,
    last_seen_at     TEXT
);

CREATE TABLE mutations (
    client_id   TEXT NOT NULL,
    mutation_id TEXT NOT NULL,
    status      TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (client_id, mutation_id)
);

CREATE INDEX idx_mutations_created_at ON mutations (created_at);

CREATE TABLE admin (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    password_hash TEXT NOT NULL,
    salt          TEXT NOT NULL,
    params_json   TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE admin_sessions (
    session_hash TEXT PRIMARY KEY,
    csrf_token   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE INDEX idx_admin_sessions_expires_at ON admin_sessions (expires_at);
