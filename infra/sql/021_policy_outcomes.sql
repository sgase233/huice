-- 政策待遇出口：与条款同一版本、同一发布闸门。
-- 首版把出口存在 policy_version 上（jsonb 数组），避免为几十行数据再拆三张表；
-- 每条出口自带 sourceSpans、reviewFinding 与 validationStatus，仍可逐条校验。
BEGIN;

ALTER TABLE policy_version
    ADD COLUMN IF NOT EXISTS outcomes jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE policy_version
    DROP CONSTRAINT IF EXISTS policy_version_outcomes_array;
ALTER TABLE policy_version
    ADD CONSTRAINT policy_version_outcomes_array
    CHECK (jsonb_typeof(outcomes) = 'array');

INSERT INTO schema_migration (id, description)
VALUES ('021_policy_outcomes', '政策待遇出口（outcomes jsonb）')
ON CONFLICT (id) DO NOTHING;

COMMIT;
