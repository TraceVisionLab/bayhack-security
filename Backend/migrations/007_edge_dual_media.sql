-- 双媒体与事件级货架层：录像/关键帧增加标注版路径，events 增加权威货架列。
ALTER TABLE recordings ADD COLUMN IF NOT EXISTS annotated_file_path TEXT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS shelf_id TEXT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS levels SMALLINT;
ALTER TABLE events ADD COLUMN IF NOT EXISTS review_reasons TEXT[] NOT NULL DEFAULT '{}';
UPDATE events e SET shelf_id = d.shelf_id, levels = d.levels FROM (SELECT DISTINCT ON (event_id) event_id, shelf_id, levels FROM action_details ORDER BY event_id, id) d WHERE d.event_id = e.id AND e.action = 'interaction';
UPDATE events SET levels = -1 WHERE action = 'interaction' AND levels IS NULL;
ALTER TABLE events ADD CONSTRAINT events_shelf_consistency CHECK ((action <> 'interaction' AND shelf_id IS NULL AND levels IS NULL AND review_reasons = '{}') OR (action = 'interaction' AND levels IS NOT NULL AND (levels = -1 OR (levels BETWEEN 1 AND 20)) AND (shelf_id IS NOT NULL OR levels = -1) AND review_reasons <@ ARRAY['level_unknown', 'shelf_unknown', 'interaction_uncertain', 'insufficient_frames']::text[]));
ALTER TABLE action_details ADD COLUMN IF NOT EXISTS annotated_image_path TEXT;
ALTER TABLE action_details ADD COLUMN IF NOT EXISTS captured_at TIMESTAMPTZ;
ALTER TABLE action_details DROP CONSTRAINT IF EXISTS action_details_levels_check;
ALTER TABLE action_details ADD CONSTRAINT action_details_levels_check CHECK (levels IS NULL OR levels = -1 OR (levels BETWEEN 1 AND 20));
CREATE INDEX IF NOT EXISTS idx_events_shelf_levels_started ON events (shelf_id, levels, started_at);
