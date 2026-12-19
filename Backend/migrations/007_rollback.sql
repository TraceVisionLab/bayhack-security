-- 回滚 007：删除双媒体与事件级货架列，恢复旧层数检查。
DROP INDEX IF EXISTS idx_events_shelf_levels_started;
ALTER TABLE action_details DROP CONSTRAINT IF EXISTS action_details_levels_check;
ALTER TABLE action_details ADD CONSTRAINT action_details_levels_check CHECK (levels IS NULL OR (levels >= 1 AND levels <= 20));
ALTER TABLE action_details DROP COLUMN IF EXISTS captured_at;
ALTER TABLE action_details DROP COLUMN IF EXISTS annotated_image_path;
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_shelf_consistency;
ALTER TABLE events DROP COLUMN IF EXISTS review_reasons;
ALTER TABLE events DROP COLUMN IF EXISTS levels;
ALTER TABLE events DROP COLUMN IF EXISTS shelf_id;
ALTER TABLE recordings DROP COLUMN IF EXISTS annotated_file_path;
