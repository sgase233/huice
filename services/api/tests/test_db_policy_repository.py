"""仓储与库表的真实数据库用例。

仅在设置 ``HUICE_TEST_DATABASE_URL`` 时运行（本地可用 infra/local 的 Compose 实例）。
每个会话使用独立 schema，结束时删除，不会影响开发库里的数据。
"""

from __future__ import annotations

from uuid import uuid4

import psycopg
import pytest
from pydantic import ValidationError, create_model
from psycopg.types.json import Jsonb

from app.errors import ApiProblem
from app.schemas import ModelUsage
from db_support import create, query_all, query_one, source
from support import MIGRATIONS

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("clean_tables")]


def test_import_persists_every_child_row(repo, database_url_schema):
    draft = create(repo)

    assert query_one(database_url_schema, "SELECT count(*) FROM policy")[0] == 1
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_version")[0] == 1
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_source")[0] == 2
    assert query_one(database_url_schema, "SELECT count(*) FROM trace_step")[0] == 1

    status, revision = query_one(
        database_url_schema, "SELECT review_status, revision::text FROM policy_version"
    )
    assert status == "pending_parse"
    assert revision == str(draft.revision)
    assert [item.kind for item in draft.sources] == ["body", "attachment"]
    assert draft.sources[0].content_hash == source("正文").content_hash


def test_new_version_reuses_the_same_policy(repo, database_url_schema):
    first = create(repo, version="v1.0")
    second = create(repo, version="v1.1", policy_id=first.id)

    assert second.id == first.id
    assert query_one(database_url_schema, "SELECT count(*) FROM policy")[0] == 1
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_version")[0] == 2
    assert second.revision != first.revision


def test_duplicate_version_conflicts_without_partial_writes(repo, database_url_schema):
    # 不带 policyId 的导入会新建政策，因此冲突只在同一 policyId 下重复版本时成立。
    first = create(repo, version="v1.0")

    with pytest.raises(ApiProblem) as info:
        create(repo, version="v1.0", policy_id=first.id)

    assert info.value.status_code == 409
    assert info.value.code == "VERSION_CONFLICT"
    assert query_one(database_url_schema, "SELECT count(*) FROM policy")[0] == 1
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_version")[0] == 1
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_source")[0] == 2


def test_unknown_policy_id_is_rejected(repo):
    with pytest.raises(ApiProblem) as info:
        create(repo, policy_id=uuid4())

    assert info.value.status_code == 422
    assert info.value.code == "POLICY_NOT_FOUND"


def test_list_paginates_with_signed_cursor(repo):
    for index in range(3):
        create(repo, version=f"v1.{index}")

    first_page = repo.list_admin_policies(status=None, policy_type=None, cursor=None, limit=2)
    assert len(first_page.items) == 2
    assert first_page.next_cursor is not None

    second_page = repo.list_admin_policies(
        status=None, policy_type=None, cursor=first_page.next_cursor, limit=2
    )
    assert len(second_page.items) == 1
    assert second_page.next_cursor is None

    seen = {item.version for item in first_page.items} | {item.version for item in second_page.items}
    assert seen == {"v1.0", "v1.1", "v1.2"}


def test_list_filters_by_status_and_type(repo):
    create(repo, version="grant-v1", type="grant")
    create(repo, version="tax-v1", type="tax")

    grants = repo.list_admin_policies(status="pending_parse", policy_type="grant", cursor=None, limit=20)
    assert [item.version for item in grants.items] == ["grant-v1"]

    taxes = repo.list_admin_policies(status="pending_parse", policy_type="tax", cursor=None, limit=20)
    assert [item.version for item in taxes.items] == ["tax-v1"]


def test_get_by_version_and_latest(repo):
    first = create(repo, version="v1.0")
    second = create(repo, version="v1.1", policy_id=first.id)

    explicit = repo.get_admin_policy(first.id, "v1.0")
    latest = repo.get_admin_policy(first.id, None)

    assert explicit.revision == first.revision
    assert latest.revision == second.revision


def test_get_unknown_version_does_not_fall_back(repo):
    first = create(repo, version="v1.0")

    with pytest.raises(ApiProblem) as info:
        repo.get_admin_policy(first.id, "v9.9")

    assert info.value.status_code == 404


def test_expired_published_version_is_listed_as_closed(repo, database_url_schema):
    draft = create(
        repo,
        version="v1.0",
        publishedAt="2025-12-01",
        effectiveFrom="2026-01-01",
        effectiveTo="2026-06-30",
    )
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "UPDATE policy_version SET review_status = 'published', reviewed_at = now() "
            "WHERE revision = %s",
            (draft.revision,),
        )
        conn.commit()

    page = repo.list_admin_policies(status="closed", policy_type=None, cursor=None, limit=20)
    assert [item.status for item in page.items] == ["closed"]

    published = repo.list_admin_policies(
        status="published", policy_type=None, cursor=None, limit=20
    )
    assert published.items == []


def test_published_version_is_immutable(repo, database_url_schema):
    draft = create(repo, version="v1.0")
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "UPDATE policy_version SET review_status = 'published', reviewed_at = now() "
            "WHERE revision = %s",
            (draft.revision,),
        )
        conn.commit()

    for statement in (
        "UPDATE policy_version SET title = '改标题' WHERE revision = %s",
        "DELETE FROM policy_version WHERE revision = %s",
        "DELETE FROM policy_source WHERE policy_version_id = "
        "(SELECT id FROM policy_version WHERE revision = %s)",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect(database_url_schema) as conn:
                conn.execute(statement, (draft.revision,))
                conn.commit()


def test_append_only_tables_reject_updates(repo, database_url_schema):
    create(repo)

    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(database_url_schema) as conn:
            conn.execute("UPDATE trace_step SET summary = '改写'")
            conn.commit()

    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(database_url_schema) as conn:
            conn.execute("DELETE FROM trace_step")
            conn.commit()


def test_schema_migration_rows_are_idempotent(database_url_schema):
    ids = [row[0] for row in query_all(database_url_schema, "SELECT id FROM schema_migration ORDER BY id")]
    assert ids == [path.stem for path in MIGRATIONS]


# ------------------------------------------------------- 002 迁移后的结构


def test_idempotent_record_roundtrip(repo):
    key = uuid4()
    revision = uuid4()
    payload = {"draft": {"revision": str(revision), "status": "pending_review"}}

    assert repo.read_idempotent("extract", key) is None

    repo.save_idempotent(
        "extract", key, "a" * 64, payload, revision, usage_semantics="explicit"
    )

    stored = repo.read_idempotent("extract", key)
    assert stored == {
        "fingerprint": "a" * 64,
        "response": payload,
        "revision": revision,
        "usage_semantics": "explicit",
    }
    # 作用域隔离：同一个键在别的接口下不算重放
    assert repo.read_idempotent("publish", key) is None


def test_idempotent_record_keeps_the_first_write_and_is_append_only(repo, database_url_schema):
    key = uuid4()
    repo.save_idempotent(
        "extract", key, "b" * 64, {"n": 1}, uuid4(), usage_semantics="legacy"
    )
    repo.save_idempotent(
        "extract", key, "c" * 64, {"n": 2}, uuid4(), usage_semantics="explicit"
    )

    stored = repo.read_idempotent("extract", key)
    assert stored["fingerprint"] == "b" * 64
    assert stored["response"] == {"n": 1}
    # 来源标记跟着首次写入那条走，不会被后来的写入覆盖
    assert stored["usage_semantics"] == "legacy"
    assert query_one(database_url_schema, "SELECT count(*) FROM idempotency_record")[0] == 1

    for statement in (
        "UPDATE idempotency_record SET revision = gen_random_uuid()",
        "DELETE FROM idempotency_record",
    ):
        with pytest.raises(psycopg.errors.CheckViolation):
            with psycopg.connect(database_url_schema) as conn:
                conn.execute(statement)
                conn.commit()


def _rc6_usage_validator():
    """rc.6 的 `ModelUsage`：字段与现在一致，但没有 `tokensUnknown`（仍是 `extra="forbid"`）。"""

    fields = {
        name: (field.annotation, field)
        for name, field in ModelUsage.model_fields.items()
        if name != "tokens_unknown"
    }
    return create_model("Rc6ModelUsage", __config__=ModelUsage.model_config, **fields)


def test_unknown_usage_flag_is_stored_with_the_replayed_response(repo):
    """rc.7 的 `tokensUnknown` 随抽取响应**整体**落进 `idempotency_record`。

    回滚口径依赖这件事：这张表只追加（删不掉），回退到 rc.6 后重放同键记录会在
    `ModelUsage`（`extra="forbid"`）处解析失败，而不是「把字段丢掉继续跑」。
    """

    usage = ModelUsage(
        mode="deepseek",
        model_version="test-model",
        input_tokens=0,
        output_tokens=0,
        elapsed_ms=7,
        tokens_unknown=True,
    )
    key = uuid4()
    revision = uuid4()
    repo.save_idempotent(
        "extract",
        key,
        "d" * 64,
        {"usage": usage.model_dump(by_alias=True, mode="json")},
        revision,
        usage_semantics="explicit",
    )

    stored = repo.read_idempotent("extract", key)
    assert stored["response"]["usage"]["tokensUnknown"] is True
    assert stored["usage_semantics"] == "explicit"
    assert ModelUsage.model_validate(stored["response"]["usage"]).tokens_unknown is True
    with pytest.raises(ValidationError):
        _rc6_usage_validator().model_validate(stored["response"]["usage"])


def test_records_written_by_the_old_code_fall_back_to_the_legacy_meaning(database_url_schema):
    """迁移 007：回退到 rc.6 期间写入的行不带这一列，DEFAULT 落 ``'legacy'``。

    这正是重放口径要的：旧代码写下的用量可能被 ``or 0`` 兜底，遗漏的一侧自动
    落到「不可信」而不是被当成已知；语义列本身也不收臆造的值。
    """

    key = uuid4()
    with psycopg.connect(database_url_schema) as conn:
        # 旧代码的 INSERT 不写 usage_semantics 这一列
        conn.execute(
            "INSERT INTO idempotency_record "
            "(scope, idempotency_key, request_fingerprint, response, revision) "
            "VALUES ('extract', %s, %s, %s, %s)",
            (key, "e" * 64, Jsonb({"usage": {"inputTokens": 120}}), uuid4()),
        )
        conn.commit()
    assert (
        query_one(
            database_url_schema,
            "SELECT usage_semantics FROM idempotency_record WHERE idempotency_key = %s",
            (key,),
        )[0]
        == "legacy"
    )

    with pytest.raises(psycopg.errors.CheckViolation):
        with psycopg.connect(database_url_schema) as conn:
            conn.execute(
                "INSERT INTO idempotency_record "
                "(scope, idempotency_key, request_fingerprint, response, revision, "
                "usage_semantics) "
                "VALUES ('extract', %s, %s, %s, %s, 'guessed')",
                (uuid4(), "f" * 64, Jsonb({}), uuid4()),
            )
            conn.commit()


def test_enterprise_fact_uses_the_contract_source_enum(database_url_schema):
    """契约 FactSource 是 user_input / synthetic_material；verified_document 不再接受。"""

    enterprise_id = uuid4()
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "INSERT INTO enterprise (id, name_synthetic, period_start, period_end) "
            "VALUES (%s, %s, %s, %s)",
            (enterprise_id, "合成演示企业", "2026-01-01", "2026-12-31"),
        )
        conn.execute(
            "INSERT INTO enterprise_fact "
            "(enterprise_id, key, period_start, period_end, unit, source, value_amount) "
            "VALUES (%s, 'taxableIncome', '2026-01-01', '2026-12-31', 'CNY', "
            "'synthetic_material', 1200000)",
            (enterprise_id,),
        )
        conn.commit()

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO enterprise_fact "
                "(enterprise_id, key, period_start, period_end, unit, source, value_amount) "
                "VALUES (%s, 'rdExpense', '2026-01-01', '2026-12-31', 'CNY', "
                "'verified_document', 500000)",
                (enterprise_id,),
            )
        conn.rollback()


def test_assessment_run_stores_period_and_supersedes(database_url_schema):
    enterprise_id, first_run, second_run = uuid4(), uuid4(), uuid4()
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "INSERT INTO enterprise (id, name_synthetic, period_start, period_end) "
            "VALUES (%s, %s, %s, %s)",
            (enterprise_id, "合成演示企业", "2026-01-01", "2026-12-31"),
        )
        insert_run = (
            "INSERT INTO assessment_run "
            "(id, enterprise_id, as_of, status, fact_version, model_or_rule_version, "
            " period_start, period_end, supersedes_run_id) "
            "VALUES (%s, %s, now(), 'queued', %s, 'rule:criteria@1', %s, %s, %s)"
        )
        conn.execute(
            insert_run,
            (first_run, enterprise_id, "1" * 64, "2026-01-01", "2026-12-31", None),
        )
        conn.execute(
            insert_run,
            (second_run, enterprise_id, "2" * 64, "2026-01-01", "2026-12-31", first_run),
        )
        conn.commit()

        period, supersedes = query_one(
            database_url_schema,
            "SELECT period_start, supersedes_run_id FROM assessment_run WHERE id = %s",
            (second_run,),
        )
        assert str(period) == "2026-01-01"
        assert supersedes == first_run

        # 期间与重算是运行快照的一部分，写入后冻结
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "UPDATE assessment_run SET period_end = '2027-12-31' WHERE id = %s",
                (second_run,),
            )
        conn.rollback()

        # status/finished_at 仍可推进
        conn.execute(
            "UPDATE assessment_run SET status = 'succeeded', finished_at = now() WHERE id = %s",
            (second_run,),
        )
        conn.commit()


def test_rc4_facts_only_accept_their_own_unit(database_url_schema):
    """006 迁移之后，``specificMarketSince`` 只能配 ``date``、``independentLegalEntity`` 只能配 ``boolean``。

    迁移把 ``enterprise_fact_key_check`` 放宽到 18 键的同时重建了配对约束；这里正反各测一次，
    防止「键加了、配对忘了」——那种情况下错配会静默入库，直到表达式按单位比较时才报
    ``CONFLICT``，看起来像数据问题。
    """

    enterprise_id = uuid4()
    with psycopg.connect(database_url_schema) as conn:
        conn.execute(
            "INSERT INTO enterprise (id, name_synthetic, period_start, period_end) "
            "VALUES (%s, %s, %s, %s)",
            (enterprise_id, "合成演示企业", "2026-01-01", "2026-12-31"),
        )
        conn.execute(
            "INSERT INTO enterprise_fact "
            "(enterprise_id, key, period_start, period_end, unit, source, value_date) "
            "VALUES (%s, 'specificMarketSince', '2026-01-01', '2026-12-31', 'date', "
            "'user_input', '2020-05-01')",
            (enterprise_id,),
        )
        conn.execute(
            "INSERT INTO enterprise_fact "
            "(enterprise_id, key, period_start, period_end, unit, source, value_boolean) "
            "VALUES (%s, 'independentLegalEntity', '2026-01-01', '2026-12-31', 'boolean', "
            "'user_input', true)",
            (enterprise_id,),
        )
        conn.commit()

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO enterprise_fact "
                "(enterprise_id, key, period_start, period_end, unit, source, value_amount) "
                "VALUES (%s, 'specificMarketSince', '2025-01-01', '2025-12-31', 'CNY', "
                "'user_input', 3)",
                (enterprise_id,),
            )
        conn.rollback()

        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO enterprise_fact "
                "(enterprise_id, key, period_start, period_end, unit, source, value_date) "
                "VALUES (%s, 'independentLegalEntity', '2025-01-01', '2025-12-31', 'date', "
                "'user_input', '2020-05-01')",
                (enterprise_id,),
            )
        conn.rollback()


def test_extraction_step_is_written_before_citation_validation(repo, database_url_schema):
    draft = create(repo)
    trace_id = str(uuid4())

    repo.save_criteria(
        policy_id=draft.id,
        version=draft.version,
        expected_revision=draft.revision,
        criteria=[],
        findings=[],
        status="pending_review",
        trace_id=trace_id,
        extraction_model="deepseek-chat",
        extraction_elapsed_ms=7,
        extraction_input_chars=42,
    )

    rows = query_all(
        database_url_schema,
        "SELECT stage, status, input_summary, model_or_rule_version, evidence_refs::text "
        "FROM trace_step WHERE trace_id = %s ORDER BY sequence",
        (trace_id,),
    )
    # 抽取是真实发生过的一步，必须排在它引发的引用校验之前。
    assert [row[0] for row in rows] == ["extraction", "citation_validation"]
    assert rows[0][1] == "ok"
    assert rows[0][2] == "抽取正文 42 字"
    assert rows[0][3] == "deepseek-chat"
    assert "policyVersion" in rows[0][4]


def test_save_without_extraction_writes_no_extraction_step(repo, database_url_schema):
    draft = create(repo)
    trace_id = str(uuid4())

    repo.save_criteria(
        policy_id=draft.id,
        version=draft.version,
        expected_revision=draft.revision,
        criteria=[],
        findings=[],
        status="pending_review",
        trace_id=trace_id,
    )

    stages = [
        row[0]
        for row in query_all(
            database_url_schema,
            "SELECT stage FROM trace_step WHERE trace_id = %s ORDER BY sequence",
            (trace_id,),
        )
    ]
    # 手工保存条款没有调用模型，不能凭空写一条抽取轨迹。
    assert stages == ["citation_validation"]


def test_a_failed_extraction_is_recorded_without_touching_the_draft(repo, database_url_schema):
    draft = create(repo)
    trace_id = str(uuid4())

    repo.record_extraction_failure(
        policy_id=draft.id,
        version=draft.version,
        trace_id=trace_id,
        status="retryable_error",
        error_code="DEPENDENCY_UNAVAILABLE",
        model_or_rule_version="deepseek-chat",
        elapsed_ms=30001,
        usage_unknown=True,
    )

    rows = query_all(
        database_url_schema,
        "SELECT stage, status, output_summary, error_code, model_or_rule_version, elapsed_ms, "
        "policy_version, evidence_refs::text FROM trace_step WHERE trace_id = %s ORDER BY sequence",
        (trace_id,),
    )
    assert len(rows) == 1
    stage, status, summary, error_code, model, elapsed_ms, version, refs = rows[0]
    assert stage == "extraction" and status == "retryable_error"
    assert error_code == "DEPENDENCY_UNAVAILABLE"
    assert model == "deepseek-chat" and elapsed_ms == 30001
    assert version == draft.version and "policyVersion" in refs
    # 用量未知要写清楚，不能写成 0 混进费用统计。
    assert "用量按未知记录" in summary

    # 独立事务：草稿状态与 revision 都不动，也没有条款被写进去。
    repo_draft = repo.get_admin_policy(draft.id, draft.version)
    assert repo_draft.revision == draft.revision
    assert repo_draft.status == "pending_parse"
    assert query_one(database_url_schema, "SELECT count(*) FROM policy_criterion")[0] == 0


def test_a_non_retryable_failure_is_recorded_as_fatal(repo, database_url_schema):
    draft = create(repo)
    trace_id = str(uuid4())

    repo.record_extraction_failure(
        policy_id=draft.id,
        version=draft.version,
        trace_id=trace_id,
        status="fatal_error",
        error_code="DEPENDENCY_UNAVAILABLE",
        model_or_rule_version="deepseek-chat",
        elapsed_ms=12,
        usage_unknown=False,
    )

    status, summary = query_one(
        database_url_schema,
        "SELECT status, output_summary FROM trace_step WHERE trace_id = %s",
        (trace_id,),
    )
    assert status == "fatal_error"
    # 只有确认「没发起调用」时才写没有用量；与「发起过但拿不到」区分开。
    assert "未发起模型调用" in summary
    assert "用量未知" not in summary


def test_policy_outcomes_round_trip_through_storage(repo, database_url_schema):
    import hashlib

    from app.integrations.storage import CriterionRecord

    draft = create(repo)
    source_row = draft.sources[0]
    quote = "符合条件的研发支出可以加计扣除。"
    span = {
        "sourceId": str(source_row.id),
        "sourceUrl": source_row.source_url,
        "sourceVersion": draft.version,
        "page": None,
        "section": "第一条",
        "quote": quote,
        "textHash": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
    }
    criterion_id = uuid4()
    outcome_id = uuid4()
    criterion = CriterionRecord(
        id=criterion_id,
        title="研发支出",
        expression={
            "op": "compare",
            "factKey": "rdExpense",
            "period": "assessment",
            "comparator": "gte",
            "value": "1000000.00",
            "unit": "CNY",
        },
        spans=[span],
        review_finding="none",
        validation_status="passed",
    )
    outcome = {
        "outcomeId": str(outcome_id),
        "title": "加计扣除",
        "description": "可按规定加计扣除",
        "outcomeType": "tax_benefit",
        "when": {"all": [str(criterion_id)], "any": [], "none": []},
        "sourceSpans": [span],
        "reviewFinding": "none",
        "validationStatus": "passed",
    }

    repo.save_criteria(
        policy_id=draft.id,
        version=draft.version,
        expected_revision=draft.revision,
        criteria=[criterion],
        findings=[],
        outcomes=[outcome],
        status="pending_review",
        trace_id=str(uuid4()),
    )

    saved = repo.get_version_for_edit(draft.id, draft.version)
    [stored] = saved.outcomes
    assert stored.outcome_id == outcome_id
    assert stored.when.all == [criterion_id]
    assert query_one(
        database_url_schema,
        "SELECT jsonb_array_length(outcomes) FROM policy_version",
    )[0] == 1


def test_a_stale_revision_fails_before_any_trace_row_is_written(repo, database_url_schema):
    draft = create(repo)
    first_trace = str(uuid4())
    conflict_trace = str(uuid4())
    repo.save_criteria(
        policy_id=draft.id,
        version=draft.version,
        expected_revision=draft.revision,
        criteria=[],
        findings=[],
        status="pending_review",
        trace_id=first_trace,
        extraction_model="deepseek-chat",
    )

    with pytest.raises(ApiProblem) as conflict:
        # 第二次仍拿旧 revision：命中 compare-and-swap 冲突。
        repo.save_criteria(
            policy_id=draft.id,
            version=draft.version,
            expected_revision=draft.revision,
            criteria=[],
            findings=[],
            status="pending_review",
            trace_id=conflict_trace,
            extraction_model="deepseek-chat",
        )

    assert conflict.value.status_code == 409
    # 冲突在第一次写库之前就返回，抽取步骤与引用校验步骤都不能留下半条。
    assert (
        query_all(
            database_url_schema,
            "SELECT 1 FROM trace_step WHERE trace_id = %s",
            (conflict_trace,),
        )
        == []
    )
