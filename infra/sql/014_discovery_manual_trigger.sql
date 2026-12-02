-- 014：记录「上一次手动触发抓取」的时刻，用来原子地落实 DISC-09 的限频窗口。
--
-- 为什么单独一列而不是查 discovery_run：
--   受理是「先答应、后运行」——子进程要过几百毫秒才写出运行行。两个并发请求在那一刻
--   都查不到 running 记录，于是双双通过限频检查、双双拿到 202（M2 在 #87 复审 P2）。
--   把受理时刻写进配置行的**同一列**，用一条带条件的 UPDATE 抢占，天然串行：
--   抢到的那一个返回 202，另一个按剩余秒数拿到 429。
--
-- 与 revision 无关：revision 是配置并发（PUT 的 If-Match）用的，限频不该改动它，
-- 否则「点一次立即抓取」会把正在编辑配置的另一个页面的 ETag 打掉。
--
-- 可重复执行：ADD COLUMN IF NOT EXISTS。

BEGIN;

ALTER TABLE discovery_settings
    ADD COLUMN IF NOT EXISTS manual_trigger_at timestamptz;

-- 只允许「过去的时间」：受理时刻由服务端 now() 写，客户端不参与。
COMMENT ON COLUMN discovery_settings.manual_trigger_at IS
    '最近一次手动触发抓取（DISC-09）的受理时刻；NULL 表示从未手动触发过。';

INSERT INTO schema_migration (id, description) VALUES (
    '014_discovery_manual_trigger', 'DISC-09 立即抓取：受理时刻列（原子限频）'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
