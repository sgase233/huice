-- 018：惠说惠做的会话与上传文件文本（一账号一会话）。
--
-- 业务口径：一个账号只维护一个当前会话；「新建对话」删除会话与未保存草稿，
-- **不动画像里已保存的事实**——会话不是画像。
--
-- 为什么要落库而不是放进程内存：API 是单 worker，重启就丢；而前端刷新后要能继续对话。
--
-- 只存文本：上传的原件不进库、不落盘（与候选正文同一口径），过期或新建对话时清掉。

BEGIN;

CREATE TABLE IF NOT EXISTS assistant_session (
    -- 一账号一会话：user_id 直接做主键，库里就不可能出现第二行。
    user_id     uuid PRIMARY KEY REFERENCES app_user (id) ON DELETE CASCADE,
    -- 消息数组：[{id, role, text, createdAt, attachments:[{fileId,name}]}]
    messages    jsonb NOT NULL DEFAULT '[]'::jsonb,
    -- 较早消息的摘要：只用于给模型拼上下文，**不作引用依据**（引用一律回库取原文）。
    summary     text NOT NULL DEFAULT '',
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),

    CONSTRAINT assistant_session_messages_is_array CHECK (jsonb_typeof(messages) = 'array')
);

CREATE TABLE IF NOT EXISTS assistant_file (
    id          uuid PRIMARY KEY,
    user_id     uuid NOT NULL REFERENCES app_user (id) ON DELETE CASCADE,
    -- 只用于回显，不参与任何路径拼接。
    file_name   text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('text', 'pdf', 'image')),
    -- 提取出的纯文本；图片在接入 OCR 前为空串（接口会明确拒绝，而不是假装读过）。
    text        text NOT NULL DEFAULT '',
    page_count  integer NOT NULL DEFAULT 1 CHECK (page_count >= 1),
    char_count  integer NOT NULL DEFAULT 0 CHECK (char_count >= 0),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS assistant_file_user_idx
    ON assistant_file (user_id, created_at DESC);

INSERT INTO schema_migration (id, description) VALUES (
    '018_assistant_session', '惠说惠做：一账号一会话的消息表与上传文件的提取文本表'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
