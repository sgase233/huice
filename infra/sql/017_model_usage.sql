-- 017：模型调用用量（每次调用一行），给「惠说惠做」等没有 run 的调用落账。
--
-- 现状：只有 discovery_run 上带 token；聊天的每轮调用无处记录，费用与配额没法对账。
-- 这张表只记计数与耗时，**不含提示词、原文与任何密钥**——对账不需要内容。
--
-- 三态口径沿用 rc.6 的约定：`tokens_unknown=true` 表示上游没给用量（此时两个计数写 0），
-- 与「真实 0」区分开，聚合时要分开统计。

BEGIN;

CREATE TABLE IF NOT EXISTS model_usage (
    id              bigserial PRIMARY KEY,
    -- 谁触发的；assistant=惠说惠做对话，discovery=政策发现候选抽取，evaluation=判断解释
    scope           text NOT NULL CHECK (scope IN ('assistant', 'discovery', 'evaluation')),
    user_id         uuid REFERENCES app_user (id) ON DELETE SET NULL,
    mode            text NOT NULL CHECK (mode IN ('fixture', 'deepseek', 'rule')),
    model           text,
    input_tokens    integer NOT NULL DEFAULT 0 CHECK (input_tokens >= 0),
    output_tokens   integer NOT NULL DEFAULT 0 CHECK (output_tokens >= 0),
    tokens_unknown  boolean NOT NULL DEFAULT false,
    elapsed_ms      integer NOT NULL DEFAULT 0 CHECK (elapsed_ms >= 0),
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS model_usage_day_idx ON model_usage (created_at DESC);
CREATE INDEX IF NOT EXISTS model_usage_user_idx ON model_usage (user_id, created_at DESC);

INSERT INTO schema_migration (id, description) VALUES (
    '017_model_usage', '模型调用用量表：按 scope/user/日聚合，区分用量未知'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
