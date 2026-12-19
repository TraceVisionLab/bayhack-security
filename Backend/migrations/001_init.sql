CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS person_profiles (
    id BIGSERIAL PRIMARY KEY,
    human_id TEXT NOT NULL UNIQUE,
    feature vector(512) NOT NULL,
    cover_path TEXT,
    first_seen_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS recordings (
    id BIGSERIAL PRIMARY KEY,
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    human_id TEXT REFERENCES person_profiles(human_id) ON DELETE RESTRICT,
    action TEXT CHECK (action IS NULL OR action IN ('in', 'out', 'interaction')),
    file_path TEXT
);

CREATE TABLE IF NOT EXISTS events (
    id BIGSERIAL PRIMARY KEY,
    human_id TEXT REFERENCES person_profiles(human_id) ON DELETE RESTRICT,
    action TEXT NOT NULL CHECK (action IN ('in', 'out', 'interaction')),
    camera_id TEXT,
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    recording_id BIGINT NOT NULL UNIQUE REFERENCES recordings(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS action_details (
    id BIGSERIAL PRIMARY KEY,
    event_id BIGINT NOT NULL REFERENCES events(id) ON DELETE RESTRICT,
    shelf_id TEXT,
    levels SMALLINT CHECK (levels IS NULL OR (levels >= 1 AND levels <= 20)),
    image_path TEXT
);

CREATE INDEX IF NOT EXISTS idx_events_human_id ON events (human_id);
CREATE INDEX IF NOT EXISTS idx_events_started_at ON events (started_at);
CREATE INDEX IF NOT EXISTS idx_action_details_event_id_id ON action_details (event_id, id);
CREATE INDEX IF NOT EXISTS idx_recordings_human_id ON recordings (human_id);
CREATE INDEX IF NOT EXISTS idx_recordings_started_at ON recordings (started_at);
