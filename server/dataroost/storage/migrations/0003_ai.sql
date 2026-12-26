-- dataroost schema version 3: AI assistant settings, conversations and pending actions

CREATE TABLE ai_settings (
    id            INTEGER PRIMARY KEY CHECK (id = 1),
    base_url      TEXT NOT NULL,
    api_key       TEXT NOT NULL,
    models_json   TEXT NOT NULL,
    default_model TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE ai_conversations (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    model      TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX idx_ai_conversations_updated_at ON ai_conversations (updated_at);

CREATE TABLE ai_messages (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
    role            TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content         TEXT NOT NULL,
    model           TEXT,
    meta_json       TEXT,
    created_at      TEXT NOT NULL
);

CREATE INDEX idx_ai_messages_conversation_created ON ai_messages (conversation_id, created_at);

CREATE TABLE ai_pending_actions (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES ai_conversations(id) ON DELETE CASCADE,
    tool_name       TEXT NOT NULL,
    arguments_json  TEXT NOT NULL,
    summary         TEXT NOT NULL,
    status          TEXT NOT NULL CHECK (status IN ('pending', 'executed', 'cancelled', 'failed')),
    result_json     TEXT,
    error_json      TEXT,
    created_at      TEXT NOT NULL,
    resolved_at     TEXT
);

CREATE INDEX idx_ai_pending_actions_conversation_created ON ai_pending_actions (conversation_id, created_at);
CREATE INDEX idx_ai_pending_actions_status ON ai_pending_actions (status);
