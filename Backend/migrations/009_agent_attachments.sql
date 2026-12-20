-- Agent message structured attachments (add-parcel-lost-trace).
-- New column only on agent_messages. Core tables, parcel tables and
-- agent_sessions are untouched. Existing rows default to an empty array.
ALTER TABLE agent_messages
    ADD COLUMN IF NOT EXISTS attachments JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE agent_messages
    ADD CONSTRAINT agent_messages_attachments_array
    CHECK (jsonb_typeof(attachments) = 'array');
