"""惠说惠做的真实数据库用例：#92 复审里「本地无法验证」的两条。

- 覆盖已有值时，批量保存要把旧值序列化成线上形态，且同键重放拿到**首次**的旧值；
- 首次请求（还没有会话行）期间发生重置，旧请求不能把内容写进新会话。

仅在设置 ``HUICE_TEST_DATABASE_URL`` 时运行。
"""

from __future__ import annotations

import hashlib
from datetime import date
from uuid import uuid4

import psycopg
import pytest

from app.agents.profile import normalize_fact_update, normalize_profile
from app.integrations.assistant import AssistantRepository, SessionStale
from app.schemas import EnterpriseInput, FactInput, FactUpdate, Period

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("clean_tables")]

YEAR = Period(start_date=date(2026, 1, 1), end_date=date(2026, 12, 31))
PROFILE_PERIOD = (date(2026, 1, 1), date(2026, 12, 31))


def _enterprise(repo):
    profile = normalize_profile(
        EnterpriseInput(
            name_synthetic="合成企业丙",
            period=YEAR,
            facts=[
                FactInput(key="region", value="440300", unit="code", period=YEAR, source="user_input"),
                FactInput(key="industry", value="C39", unit="code", period=YEAR, source="user_input"),
                FactInput(
                    key="rdExpense",
                    value="100000.0",  # 故意写成非两位，验证序列化会补成 100000.00
                    unit="CNY",
                    period=YEAR,
                    source="user_input",
                ),
            ],
        )
    )
    return repo.create_enterprise(profile=profile, trace_id=str(uuid4()))


def _fact(value: str):
    return normalize_fact_update(
        key="rdExpense",
        update=FactUpdate(value=value, unit="CNY", period=YEAR, source="user_input"),
        profile_period=PROFILE_PERIOD,
    )


def test_batch_save_serialises_the_previous_value_and_replays_it(repo):
    """覆盖 10 万 → 12 万：旧值必须是 "100000.00"，重放也必须是首次那个旧值。"""

    enterprise = _enterprise(repo)
    key = uuid4()
    # 指纹列有约束：必须是 64 位十六进制，与路由算出来的形状一致
    fingerprint = hashlib.sha256(b"fp-db-1").hexdigest()

    first = repo.apply_facts_batch(
        enterprise_id=enterprise.id,
        facts=[_fact("120000.00")],
        trace_id=str(uuid4()),
        idempotency_key=key,
        fingerprint=fingerprint,
    )

    assert first["applied"][0]["previousValue"] == "100000.00"

    replay = repo.apply_facts_batch(
        enterprise_id=enterprise.id,
        facts=[_fact("120000.00")],
        trace_id=str(uuid4()),
        idempotency_key=key,
        fingerprint=fingerprint,
    )

    # 重放返回的是首次写入的响应：旧值仍是 10 万，而不是被覆盖后的 12 万
    assert replay == first
    assert replay["applied"][0]["previousValue"] == "100000.00"


def _create_user(database_url_schema: str) -> str:
    user_id = uuid4()
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "INSERT INTO app_user (id, username, password_hash, role) "
            "VALUES (%s, %s, %s, 'enterprise')",
            (user_id, f"assistant.{user_id.hex[:8]}", "x"),
        )
    return str(user_id)


def test_a_reset_during_the_first_request_blocks_the_stale_write(db, database_url_schema):
    """首次请求读到「没有会话」，期间被重置，旧请求不能把消息写进新会话。"""

    repository = AssistantRepository(db)
    user_id = _create_user(database_url_schema)
    from uuid import UUID

    uid = UUID(user_id)

    # 首次请求：此刻还没有会话行，版本是 None
    assert repository.get_session(uid) is None

    # 用户点了「新建对话」——现在有一行空会话 + 新的 session_id
    repository.reset_session(uid)
    fresh = repository.get_session(uid)
    assert fresh is not None and fresh["messages"] == []
    new_version = str(fresh["session_id"])

    # 旧请求完成时带着 None 版本回来：必须被拒，且新会话保持为空
    with pytest.raises(SessionStale):
        repository.append_messages(
            uid,
            new_messages=[{"id": "c1", "role": "user", "text": "研发费用 12 万元"}],
            expected_session_id=None,
        )
    assert repository.get_session(uid)["messages"] == []

    # 旧请求上传的文件也不能落进新会话
    with pytest.raises(SessionStale):
        repository.save_file(
            uid,
            name="研发.txt",
            kind="text",
            text="2026 年研发费用 12 万元",
            page_count=1,
            pages=[{"page": 1, "text": "2026 年研发费用 12 万元", "ocr": False}],
            expected_session_id=None,
        )

    # 带着当前版本重试才成功
    repository.append_messages(
        uid,
        new_messages=[{"id": "c2", "role": "user", "text": "研发费用 12 万元"}],
        expected_session_id=new_version,
    )
    stored = repository.get_session(uid)["messages"]
    assert len(stored) == 1


def test_each_reset_rotates_the_session_version(db, database_url_schema):
    repository = AssistantRepository(db)
    from uuid import UUID

    uid = UUID(_create_user(database_url_schema))
    repository.reset_session(uid)
    first = str(repository.get_session(uid)["session_id"])
    repository.reset_session(uid)
    second = str(repository.get_session(uid)["session_id"])

    assert first != second

def test_session_writes_serialise_on_the_user_lock(db, database_url_schema):
    """会话写入按用户串行：另一个事务持有用户锁时，重置必须等待。

    这条覆盖「没有会话行时 FOR UPDATE 锁不住」的分支——M2 在 #92 复审 P1-2 指出的
    交错正是靠这把事务级 advisory lock 排除的。
    """

    import threading
    import time

    repository = AssistantRepository(db)
    from uuid import UUID

    uid = UUID(_create_user(database_url_schema))
    repository.reset_session(uid)

    started = threading.Event()
    finished = threading.Event()

    def reset_again() -> None:
        started.set()
        repository.reset_session(uid)
        finished.set()

    with psycopg.connect(database_url_schema) as holder:
        holder.execute(
            "SELECT pg_advisory_xact_lock(hashtext('assistant.session'), hashtext(%s))",
            (str(uid),),
        )
        worker = threading.Thread(target=reset_again)
        worker.start()
        assert started.wait(5)
        time.sleep(0.2)
        assert not finished.is_set(), "持有用户锁时，另一个会话写入应当被挡住"
        holder.commit()

    worker.join(10)
    assert finished.is_set()
