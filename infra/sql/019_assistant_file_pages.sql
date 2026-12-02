-- 019：上传文件按页保存提取文本，让草稿能引用「第几页的原句」。
--
-- 原来只存整篇 `text`，引用只能定位到文件级；PDF 尤其需要页码（审核员要能翻到那一页）。
-- `pages` 是数组：[{page: 1, text: "...", ocr: true|false}]，`ocr` 标记这一页的文字是
-- 文本层还是识别出来的——两者在核对时的可信度不同，界面可以据此提示。
--
-- 整篇 `text` 保留：检索与整篇引用仍然用它，`pages` 只负责定位。

BEGIN;

ALTER TABLE assistant_file
    ADD COLUMN IF NOT EXISTS pages jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE assistant_file DROP CONSTRAINT IF EXISTS assistant_file_pages_is_array;
ALTER TABLE assistant_file ADD CONSTRAINT assistant_file_pages_is_array
    CHECK (jsonb_typeof(pages) = 'array');

INSERT INTO schema_migration (id, description) VALUES (
    '019_assistant_file_pages', '上传文件按页保存文本与是否 OCR，供草稿引用页码'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
