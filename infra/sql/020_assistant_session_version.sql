-- 020：给会话加一个「会话版本」（session_id），用来挡住「重置之后旧请求又写回来」。
--
-- 场景（M2 在 #92 复审 P1-6）：请求开始时读历史、调模型/OCR，最后按 user_id 追加；
-- 这中间用户点了「新建对话」，会话被删并重建——旧请求完成后会把内容写进**新会话**。
--
-- 做法：重置会删行，下次追加时生成新的 session_id；写入时带上请求开始时读到的
-- session_id，对不上就拒绝（路由返回 409 SESSION_STALE），新会话保持为空。

BEGIN;

ALTER TABLE assistant_session
    ADD COLUMN IF NOT EXISTS session_id uuid NOT NULL DEFAULT gen_random_uuid();

INSERT INTO schema_migration (id, description) VALUES (
    '020_assistant_session_version', '惠说惠做：会话版本号，挡住重置后旧请求回写'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
