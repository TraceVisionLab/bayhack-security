-- 回滚 006：恢复旧单特征列并以 slot=1 模板回填，随后删除模板表。
ALTER TABLE person_profiles ADD COLUMN IF NOT EXISTS feature vector(512);
UPDATE person_profiles p SET feature = t.feature FROM person_templates t WHERE t.profile_id = p.id AND t.slot = 1;
DROP TABLE IF EXISTS person_templates;
