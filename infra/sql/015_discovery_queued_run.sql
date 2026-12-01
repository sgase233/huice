-- 015：给发现运行加一个「已受理、尚未开跑」的状态 queued（DISC-09）。
--
-- 为什么需要它：手动触发是「先答应、后运行」——接口返回 202 时子进程还没拿到运行锁。
-- 若不落记录，审核员手里只有一个 202：定时器抢先拿到锁时这一轮会被跳过，而审核员
-- 既查不到「我这轮跳过了」，10 分钟的名额也已经用掉（M2 在 #87 复审 P1）。
-- 所以受理时就落一行 queued 并把它 id 交给子进程：拿到锁就改成 running 继续跑，
-- 拿不到锁就收成 failed + terminal_reason=lock_lost——两种情况都查得到这条记录。
--
-- 可重复执行：先按默认名删约束再重建（PostgreSQL 给列级 CHECK 的默认名是
-- <table>_<column>_check）。

BEGIN;

ALTER TABLE discovery_run DROP CONSTRAINT IF EXISTS discovery_run_status_check;
ALTER TABLE discovery_run ADD CONSTRAINT discovery_run_status_check
    CHECK (status IN ('queued', 'running', 'succeeded', 'partial_failed', 'failed'));

-- 原约束要求「非 running 就必须有结束时间与终态原因」；queued 是「已受理、还没开跑」，
-- 这两列都为空是正常的，所以放它一马。
ALTER TABLE discovery_run DROP CONSTRAINT IF EXISTS discovery_run_finish;
ALTER TABLE discovery_run ADD CONSTRAINT discovery_run_finish CHECK (
    (status IN ('queued', 'running') AND finished_at IS NULL AND terminal_reason IS NULL)
    OR (status <> 'queued' AND status <> 'running'
        AND finished_at IS NOT NULL AND terminal_reason IS NOT NULL)
);

-- 接管：queued → running 需要把 started_at/trigger 改成真实开跑时间，原守卫只允许改
-- 状态与计数；另外启动器失败时要能删掉那行 queued（原守卫一律禁止删除）。
CREATE OR REPLACE FUNCTION guard_discovery_run_update() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id <> OLD.id THEN
        RAISE EXCEPTION '发现运行的主键不允许修改（run %）', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status = 'queued' THEN
        RETURN NEW;
    END IF;
    IF NEW.started_at <> OLD.started_at
       OR NEW.trigger <> OLD.trigger THEN
        RAISE EXCEPTION '发现运行只允许更新状态与计数（run %）', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION guard_discovery_run_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'queued' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION '运行记录不允许删除（run %）', OLD.id
        USING ERRCODE = 'check_violation';
END;
$$;

DROP TRIGGER IF EXISTS discovery_run_no_delete ON discovery_run;
CREATE TRIGGER discovery_run_no_delete
    BEFORE DELETE ON discovery_run
    FOR EACH ROW EXECUTE FUNCTION guard_discovery_run_delete();

CREATE INDEX IF NOT EXISTS discovery_run_queued_idx
    ON discovery_run (started_at DESC) WHERE status = 'queued';

INSERT INTO schema_migration (id, description) VALUES (
    '015_discovery_queued_run', '发现运行：受理即落 queued 行，202 可追踪到结果'
) ON CONFLICT (id) DO NOTHING;

COMMIT;
