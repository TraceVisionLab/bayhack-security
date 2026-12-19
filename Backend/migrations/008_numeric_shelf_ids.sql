-- Reject ambiguous identifiers before casting. INTEGER also checks overflow.
CREATE DOMAIN pg_temp.shelf_digits AS text CHECK (VALUE ~ '^[1-9][0-9]*$');

ALTER TABLE parcel_records
    ALTER COLUMN shelf_id TYPE INTEGER USING shelf_id::pg_temp.shelf_digits::integer,
    ADD CONSTRAINT parcel_records_shelf_positive CHECK (shelf_id > 0);
ALTER TABLE events
    ALTER COLUMN shelf_id TYPE INTEGER USING shelf_id::pg_temp.shelf_digits::integer,
    ADD CONSTRAINT events_shelf_positive CHECK (shelf_id > 0);
ALTER TABLE action_details
    ALTER COLUMN shelf_id TYPE INTEGER USING shelf_id::pg_temp.shelf_digits::integer,
    ADD CONSTRAINT action_details_shelf_positive CHECK (shelf_id > 0);

UPDATE agent_messages m SET citations = (
    SELECT jsonb_agg(
        CASE WHEN item->>'shelf_id' IS NULL THEN item
             ELSE jsonb_set(item, '{shelf_id}', to_jsonb((item->>'shelf_id')::pg_temp.shelf_digits::integer))
        END ORDER BY pos)
    FROM jsonb_array_elements(m.citations) WITH ORDINALITY AS citation(item, pos)
)
WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(m.citations) item WHERE item->>'shelf_id' IS NOT NULL);

UPDATE video_analyses
SET interaction_review = jsonb_set(interaction_review, '{observed,shelf_id}',
    to_jsonb((interaction_review #>> '{observed,shelf_id}')::pg_temp.shelf_digits::integer))
WHERE interaction_review #>> '{observed,shelf_id}' IS NOT NULL;

DROP DOMAIN pg_temp.shelf_digits;
