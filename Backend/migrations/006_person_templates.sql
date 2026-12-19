-- 多模板人物特征：512 维向量从主表单列迁至子表，槽位 1-5。
-- 前置条件：部署方已备份并清空模拟数据，旧单特征不回填。
CREATE TABLE IF NOT EXISTS person_templates (
    id BIGSERIAL PRIMARY KEY,
    profile_id BIGINT NOT NULL REFERENCES person_profiles(id) ON DELETE CASCADE,
    slot SMALLINT NOT NULL CHECK (slot BETWEEN 1 AND 5),
    feature vector(512) NOT NULL,
    captured_at TIMESTAMPTZ NOT NULL,
    model_version TEXT NOT NULL,
    UNIQUE (profile_id, slot)
);
CREATE INDEX IF NOT EXISTS idx_person_templates_model_profile ON person_templates (model_version, profile_id);
ALTER TABLE person_profiles DROP COLUMN IF EXISTS feature;
