-- 回滚 009：删除助手消息的结构化附件列。
ALTER TABLE agent_messages DROP CONSTRAINT IF EXISTS agent_messages_attachments_array;
ALTER TABLE agent_messages DROP COLUMN IF EXISTS attachments;
