-- dataroost schema version 2: optional client token expiration

ALTER TABLE clients ADD COLUMN expires_at TEXT;
