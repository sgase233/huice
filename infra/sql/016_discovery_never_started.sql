-- 016：给发现运行补一个终态 never_started——受理了但没开跑（DISC-09）。
--
-- 场景（M2 在 #87 复审 P1）：接口已经返回 202 与 runId，之后
--   ① 子进程启动时发现功能被关闭；
--   ② 子进程起不来（数据库连接不可用、进程直接崩）；
--   ③ 受理后长时间没有任何进程接管（超过 10 分钟仍 queued）。
-- 这几种情况下那一行 queued 会永远挂着，用户拿着 runId 却等不到结果。终态收成
-- never_started，并说明「本轮从未开始」，与「跑了但失败」区分开。
--
-- 可重复执行：先按默认名删约束再重建（列级 CHECK 的默认名是 <table>_<column>_check）。

BEGIN;

ALTER TABLE discovery_run DROP CONSTRAINT IF EXISTS discovery_run_terminal_reason_check;
ALTER TABLE discovery_run ADD CONSTRAINT discovery_run_terminal_reason_check
    CHECK (terminal_reason IN (
        'completed', 'no_new_policy', 'fetch_failed', 'partial_failed',
        'budget_exceeded', 'oversize', 'timeout', 'lock_lost', 'never_started'
    ));

INSERT INTO schema_migration (id, description) VALUES (
    '016_discovery_never_started', '发现运行：受理后未开跑的终态（含超时回收）'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
