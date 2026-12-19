-- Frontend read-path indexes (DATABASE_DESIGN.md v0.3, section 4.2)
-- Indexes only: no table, column, type, nullability or constraint changes
CREATE INDEX IF NOT EXISTS idx_events_human_id_id ON events (human_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_events_action_id ON events (action, id DESC);
CREATE INDEX IF NOT EXISTS idx_events_camera_id_id ON events (camera_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_events_started_at_action ON events (started_at, action);
CREATE INDEX IF NOT EXISTS idx_action_details_shelf_levels_event_id ON action_details (shelf_id, levels, event_id);
