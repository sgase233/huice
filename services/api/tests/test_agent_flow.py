"""在线链路端到端（FR-04/FR-05/FR-08）：画像 → 判断 → 读取。

验收锚点来自分工计划 10/28 一行：「行业排除→不满足」「缺事实→证据不足」。这里用
无数据库的假仓储跑完整 HTTP 流程，确认四态、缺失事实、补问、证据与轨迹都落在
同一次运行上，并且未被发布的政策不会「悄悄跳过」。
"""

from __future__ import annotations

import logging

import pytest

from app.errors import ApiProblem
from app.integrations.llm import LlmResult
from support import published_draft

YEAR = {"startDate": "2026-01-01", "endDate": "2026-12-31"}

INDUSTRY_GATE = {
    "op": "industry_exclusion",
    "factKey": "industry",
    "period": "assessment",
    "excluded": ["F51", "F52"],
}

INCOME_GATE = {
    "op": "compare",
    "factKey": "taxableIncome",
    "period": "assessment",
    "comparator": "gte",
    "value": "3000000.00",
    "unit": "CNY",
}

AS_OF = "2026-10-23T10:00:00+08:00"


def enterprise_payload(industry: str = "F51", income=None) -> dict:
    return {
        "nameSynthetic": "合成企业A",
        "period": YEAR,
        "facts": [
            {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
            {"key": "industry", "value": industry, "unit": "code", "period": YEAR, "source": "user_input"},
            {"key": "taxableIncome", "value": income, "unit": "CNY", "period": YEAR, "source": "user_input"},
        ],
    }


def create_enterprise(client, **kwargs) -> dict:
    response = client.post("/api/v1/enterprises", json=enterprise_payload(**kwargs))
    assert response.status_code == 201, response.text
    return response.json()


def create_run(client, enterprise_id: str, policy_ids: list[str], **extra) -> dict:
    body = {"enterpriseId": enterprise_id, "policyIds": policy_ids, "asOf": AS_OF, "period": YEAR}
    body.update(extra)
    response = client.post("/api/v1/assessment-runs", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_industry_exclusion_ends_in_not_satisfied(client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    assert assessment["result"] == "not_satisfied"
    assert assessment["criteriaResults"][0]["result"] == "not_satisfied"
    assert assessment["missingFacts"] == []
    assert assessment["nextQuestion"] is None
    # 证据必须带可回溯的来源与原文片段，不能只有一句结论。
    evidence = assessment["criteriaResults"][0]["evidenceRefs"][0]
    assert evidence["sourceUrl"].startswith("https://www.sz.gov.cn/")
    assert evidence["quote"]
    assert len(evidence["textHash"]) == 64


def test_missing_fact_ends_in_insufficient_evidence_with_one_question(client, repository):
    policy = published_draft(expressions=[INCOME_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)  # taxableIncome 为 null＝未知

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    assert assessment["result"] == "insufficient_evidence"
    assert assessment["missingFacts"] == [{"key": "taxableIncome", "period": YEAR}]
    question = assessment["nextQuestion"]
    assert question["factRef"] == {"key": "taxableIncome", "period": YEAR}
    assert question["rank"] == 1
    assert question["reason"]


def test_only_policies_missing_the_question_get_it(client, repository):
    """全局只有一问；受影响的政策才带 nextQuestion，其余为 null。"""

    income_policy = published_draft(expressions=[INCOME_GATE])
    industry_policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.extend([income_policy, industry_policy])
    enterprise = create_enterprise(client)

    run = create_run(client, enterprise["id"], [str(income_policy.id), str(industry_policy.id)])

    by_policy = {item["policyId"]: item for item in run["assessments"]}
    assert by_policy[str(income_policy.id)]["nextQuestion"] is not None
    assert by_policy[str(industry_policy.id)]["nextQuestion"] is None


def test_decided_policy_reports_no_missing_facts_even_with_an_unknown_criterion(client, repository):
    """政策已判不满足时，另一条条件缺的事实不挡结论，也不该进 missingFacts 或补问。"""

    policy = published_draft(expressions=[INDUSTRY_GATE, INCOME_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)  # industry=F51 已排除；taxableIncome 未知

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    assert assessment["result"] == "not_satisfied"
    assert assessment["missingFacts"] == []
    assert assessment["nextQuestion"] is None
    # 条件级仍如实标出自己的未知事实，只是不再冒充「挡住结论」的政策级缺失。
    assert assessment["criteriaResults"][1]["result"] == "insufficient_evidence"


def test_skipped_fact_refs_remove_the_question_but_not_the_result(client, repository):
    policy = published_draft(expressions=[INCOME_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)

    run = create_run(
        client,
        enterprise["id"],
        [str(policy.id)],
        skippedFactRefs=[{"key": "taxableIncome", "period": YEAR}],
    )

    assessment = run["assessments"][0]
    assert assessment["nextQuestion"] is None
    # 跳过只是不再追问，事实仍未知，结论不能因此变成不满足。
    assert assessment["result"] == "insufficient_evidence"


def test_unpublished_policy_fails_the_whole_run(client, repository):
    draft = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(draft.model_copy(update={"status": "pending_review"}))
    enterprise = create_enterprise(client)

    response = client.post(
        "/api/v1/assessment-runs",
        json={
            "enterpriseId": enterprise["id"],
            "policyIds": [str(draft.id)],
            "asOf": AS_OF,
            "period": YEAR,
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "POLICY_NOT_PUBLISHED"
    assert repository.saved_runs == []


def test_run_snapshots_trace_steps_and_two_runs_never_share_an_id(client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)

    first = create_run(client, enterprise["id"], [str(policy.id)])
    second = create_run(client, enterprise["id"], [str(policy.id)])

    assert first["id"] != second["id"]
    saved = repository.saved_runs[0]
    assert [step.stage for step in saved["trace_steps"]] == [
        "profile",
        "retrieval",
        "evaluation",
        "questioning",
        "explanation",
    ]
    # 运行里保存的是所用政策版本的内部 ID，供读取时重算有效性。
    assert saved["policy_version_ids"][policy.id] is not None


class _CountingLlm:
    """真实模型分支的最小替身：只回一句改写，用量固定，便于断言轨迹与日志口径。"""

    mode = "deepseek"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *, system: str, user: str, max_tokens: int = 1024) -> LlmResult:
        self.calls += 1
        return LlmResult(
            text="模型改写后的说明。",
            model="deepseek-chat",
            prompt_tokens=11,
            completion_tokens=22,
            elapsed_ms=8,
        )


def test_explanation_trace_records_model_tokens_once_per_call(app, client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    llm = _CountingLlm()
    app.state.llm = llm
    enterprise = create_enterprise(client)

    create_run(client, enterprise["id"], [str(policy.id)])

    steps = repository.saved_runs[0]["trace_steps"]
    explanation = [step for step in steps if step.stage == "explanation"][0]
    assert llm.calls == 1
    # 用量只进轨迹摘要，不进契约响应：TraceStep 没有 token 字段。
    assert "模型 tokens 入 11 出 22" in explanation.output_summary
    assert explanation.output_summary.endswith(f"{policy.id}=deepseek")


class _FailingLlm:
    """解释用模型直接失败：判断照常返回，但这次调用要留一行、用量记未知。"""

    mode = "deepseek"
    model_name = "deepseek-chat"

    def complete(self, *, system: str, user: str, max_tokens: int = 1024) -> LlmResult:
        raise ApiProblem(
            503, "DEPENDENCY_UNAVAILABLE", "模型服务暂不可用。",
            retryable=True, usage_unknown=True,
        )


def test_a_failed_explanation_call_is_logged_with_unknown_usage(
    app, client, repository, caplog
):
    caplog.set_level(logging.INFO)
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    app.state.llm = _FailingLlm()
    enterprise = create_enterprise(client)

    body = create_run(client, enterprise["id"], [str(policy.id)])

    # 模型失败不影响判断：结论与降级警告照常返回。
    assert body["assessments"][0]["explanationMode"] == "saved"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("model_call")][-1]
    # 失败也要有一行：模型可能已被调用并计费，不能因为降级就从记录里消失。
    assert "outcome=error" in line and "usage=unknown" in line
    explanation = [
        step for step in repository.saved_runs[0]["trace_steps"] if step.stage == "explanation"
    ][0]
    # 未知用量单列，不能与已知 tokens 相加。
    assert "另有 1 次调用用量未知" in explanation.output_summary
    assert "tokens" not in explanation.output_summary


class _NoUsageLlm:
    """回答拿到了、上游却没给用量：措辞照用，但用量必须按未知记。"""

    mode = "deepseek"
    model_name = "deepseek-chat"

    def complete(self, *, system: str, user: str, max_tokens: int = 1024) -> LlmResult:
        return LlmResult(
            text="模型改写后的说明。",
            model="deepseek-chat",
            prompt_tokens=0,
            completion_tokens=0,
            elapsed_ms=9,
            usage_known=False,
        )


def test_a_successful_call_without_usage_is_counted_as_unknown_not_zero(
    app, client, repository, caplog
):
    caplog.set_level(logging.INFO)
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    app.state.llm = _NoUsageLlm()
    enterprise = create_enterprise(client)

    body = create_run(client, enterprise["id"], [str(policy.id)])

    assert body["assessments"][0]["explanationMode"] == "deepseek"
    line = [r.getMessage() for r in caplog.records if r.getMessage().startswith("model_call")][-1]
    # 成功但缺用量：不能写 usage=known prompt=0，那是把未知当成真实零用量。
    assert "outcome=ok" in line and "usage=unknown" in line
    assert "prompt=unknown" in line and "completion=unknown" in line
    explanation = [
        step for step in repository.saved_runs[0]["trace_steps"] if step.stage == "explanation"
    ][0]
    assert "另有 1 次调用用量未知" in explanation.output_summary
    assert "tokens" not in explanation.output_summary


def test_explanation_trace_has_no_token_note_when_the_model_is_not_used(client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)

    create_run(client, enterprise["id"], [str(policy.id)])

    explanation = [
        step for step in repository.saved_runs[0]["trace_steps"] if step.stage == "explanation"
    ][0]
    assert "tokens" not in explanation.output_summary
    assert explanation.output_summary.endswith(f"{policy.id}=fixture")


def test_supersedes_must_match_enterprise_policies_and_period(client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)
    old = create_run(client, enterprise["id"], [str(policy.id)])

    other_year = {"startDate": "2025-01-01", "endDate": "2025-12-31"}
    response = client.post(
        "/api/v1/assessment-runs",
        json={
            "enterpriseId": enterprise["id"],
            "policyIds": [str(policy.id)],
            "asOf": AS_OF,
            "period": other_year,
            "supersedesRunId": old["id"],
        },
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_recompute_links_to_the_previous_run(client, repository):
    policy = published_draft(expressions=[INCOME_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)
    first = create_run(client, enterprise["id"], [str(policy.id)])

    second = create_run(client, enterprise["id"], [str(policy.id)], supersedesRunId=first["id"])

    assert second["id"] != first["id"]
    assert second["supersedesRunId"] == first["id"]


@pytest.mark.parametrize(
    "payload",
    [
        {"policyIds": []},
        {"period": {"startDate": "2026-12-31", "endDate": "2026-01-01"}},
        {"policyIds": ["dup"]},
    ],
)
def test_invalid_run_requests_are_rejected(client, repository, payload):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)

    body = {"enterpriseId": enterprise["id"], "policyIds": [str(policy.id)], "asOf": AS_OF, "period": YEAR}
    body.update(payload)
    if payload.get("policyIds") == ["dup"]:
        body["policyIds"] = [str(policy.id), str(policy.id)]

    response = client.post("/api/v1/assessment-runs", json=body)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_read_run_round_trips_the_saved_snapshot(client, repository):
    policy = published_draft(expressions=[INDUSTRY_GATE])
    repository.drafts.append(policy)
    enterprise = create_enterprise(client)
    run = create_run(client, enterprise["id"], [str(policy.id)])

    response = client.get(f"/api/v1/assessment-runs/{run['id']}")

    assert response.status_code == 200
    assert response.json() == run


@pytest.mark.parametrize(
    "run_id, status",
    [("00000000-0000-4000-8000-000000000000", 404), ("not-a-uuid", 400)],
)
def test_read_run_errors(client, run_id, status):
    response = client.get(f"/api/v1/assessment-runs/{run_id}")

    assert response.status_code == status


def test_policy_outcomes_are_evaluated_and_summarised(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE])
    criterion = policy.criteria[0]
    span = criterion.source_spans[0]
    outcome = PolicyOutcome.model_validate(
        {
            "outcomeId": str(uuid4()),
            "title": "所得税优惠",
            "description": "符合条件的企业可按规定享受优惠",
            "outcomeType": "tax_benefit",
            "when": {"all": [str(criterion.id)], "any": [], "none": []},
            "sourceSpans": [span.model_dump(by_alias=True)],
            "reviewFinding": "none",
            "validationStatus": "passed",
            "relationship": "stackable",
            "benefitRatio": "0.1",
            "benefitBase": "taxableIncome",
            "benefitCap": "400000.00",
        }
    )
    policy = policy.model_copy(update={"outcomes": [outcome]})
    repository.drafts.append(policy)
    enterprise = create_enterprise(client, income="5000000.00")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    [result] = assessment["outcomes"]
    assert result["outcomeId"] == str(outcome.outcome_id)
    assert result["status"] == "matched"
    assert result["conditions"][0]["criterionId"] == str(criterion.id)
    assert result["evidenceRefs"][0]["quote"] == span.quote
    assert result["estimatedAmount"] == "400000.00"
    assert "可叠加" in assessment["benefitSummary"]
    assert "400000.00" in assessment["benefitSummary"]
    # 测算基数也要进入失效依赖，否则收入变化不会让旧金额失效。
    from datetime import date

    dependencies = repository.saved_runs[-1]["dependencies"][policy.id]
    assert ("taxableIncome", date(2026, 1, 1), date(2026, 12, 31)) in dependencies


def test_a_failed_status_write_does_not_mask_the_original_error():
    """连接在评估期间断了：fail() 落不进库，客户端仍要看到原始错误，不是新抛的 500。"""

    from datetime import date
    from uuid import uuid4

    from app.agents.contracts import AgentContext
    from app.agents.orchestrator import assess
    from app.errors import ApiProblem
    from app.schemas import AssessmentInput

    class BrokenSession:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def fail(self, error_category):
            raise RuntimeError("connection lost")

    class Enterprise:
        id = uuid4()
        facts = []
        fact_version = "f" * 64

    class Repository:
        def get_enterprise(self, enterprise_id):
            return Enterprise()

        def begin_run(self, header):
            return BrokenSession()

        def published_policy_snapshots(self, policy_ids):
            raise ApiProblem(422, "POLICY_NOT_PUBLISHED", "存在尚未审核发布的政策。")

    request = AssessmentInput.model_validate(
        {
            "enterpriseId": str(uuid4()),
            "policyIds": [str(uuid4())],
            "asOf": "2026-10-23T10:00:00+08:00",
            "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        }
    )
    context = AgentContext(
        trace_id="t", as_of=request.as_of, period=(date(2026, 1, 1), date(2026, 12, 31))
    )

    with pytest.raises(ApiProblem) as caught:
        assess(request=request, context=context, repository=Repository(), llm=None)
    assert caught.value.code == "POLICY_NOT_PUBLISHED"


def test_mutually_exclusive_outcomes_both_turn_into_conflict(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE])
    criterion = policy.criteria[0]
    span = criterion.source_spans[0]
    outcomes = [
        PolicyOutcome.model_validate(
            {
                "outcomeId": str(uuid4()),
                "title": title,
                "description": "互斥待遇",
                "outcomeType": "funding",
                "when": {"all": [str(criterion.id)], "any": [], "none": []},
                "sourceSpans": [span.model_dump(by_alias=True)],
                "reviewFinding": "none",
                "validationStatus": "passed",
                "relationship": "exclusive",
                "mutexGroup": "tier",
            }
        )
        for title in ("高档待遇", "低档待遇")
    ]
    policy = policy.model_copy(update={"outcomes": outcomes})
    repository.drafts.append(policy)
    enterprise = create_enterprise(client, income="5000000.00")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    assert [item["status"] for item in assessment["outcomes"]] == ["conflict", "conflict"]
    assert "互斥" in assessment["outcomes"][0]["note"]
    assert "人工核对" in assessment["benefitSummary"]


def test_policy_standard_amount_is_not_reported_as_an_estimate(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE])
    criterion = policy.criteria[0]
    span = criterion.source_spans[0]
    outcome = PolicyOutcome.model_validate(
        {
            "outcomeId": str(uuid4()),
            "title": "固定标准",
            "description": "政策写明固定标准",
            "outcomeType": "funding",
            "when": {"all": [str(criterion.id)], "any": [], "none": []},
            "sourceSpans": [span.model_dump(by_alias=True)],
            "reviewFinding": "none",
            "validationStatus": "passed",
            "benefitAmount": "500000.00",
        }
    )
    policy = policy.model_copy(update={"outcomes": [outcome]})
    repository.drafts.append(policy)
    enterprise = create_enterprise(client, income="5000000.00")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    [result] = assessment["outcomes"]
    assert result["policyAmount"] == "500000.00"
    assert result["estimatedAmount"] is None
    assert "政策写明的标准或上限" in assessment["benefitSummary"]
    assert "按本次企业事实测算" not in assessment["benefitSummary"]


def test_policy_cap_only_is_returned_and_summarised(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE])
    criterion = policy.criteria[0]
    span = criterion.source_spans[0]
    outcome = PolicyOutcome.model_validate(
        {
            "outcomeId": str(uuid4()),
            "title": "最高限额",
            "description": "政策只写最高限额",
            "outcomeType": "funding",
            "when": {"all": [str(criterion.id)], "any": [], "none": []},
            "sourceSpans": [span.model_dump(by_alias=True)],
            "reviewFinding": "none",
            "validationStatus": "passed",
            "benefitCap": "800000.00",
        }
    )
    policy = policy.model_copy(update={"outcomes": [outcome]})
    repository.drafts.append(policy)
    enterprise = create_enterprise(client, income="5000000.00")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    [result] = assessment["outcomes"]
    assert result["policyCap"] == "800000.00"
    assert result["estimatedAmount"] is None
    assert "上限为 800000.00 元" in assessment["benefitSummary"]


def test_summary_separates_missed_conditions_from_triggered_prohibitions(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE, INDUSTRY_GATE, INDUSTRY_GATE])
    first, second, third = policy.criteria
    span = first.source_spans[0]
    outcome = PolicyOutcome.model_validate(
        {
            "outcomeId": str(uuid4()),
            "title": "混合组合待遇",
            "description": "any 分支满足但仍触发禁止条件",
            "outcomeType": "other",
            "when": {
                "all": [],
                "any": [str(first.id), str(second.id)],
                "none": [str(third.id)],
            },
            "sourceSpans": [span.model_dump(by_alias=True)],
            "reviewFinding": "none",
            "validationStatus": "passed",
        }
    )
    policy = policy.model_copy(update={"outcomes": [outcome]})
    repository.drafts.append(policy)
    # 收入不满足 INCOME_GATE；行业 C39 满足 INDUSTRY_GATE。
    enterprise = create_enterprise(client, income="1000000.00", industry="C39")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    [result] = assessment["outcomes"]
    assert result["status"] == "not_matched"
    assert "已触发禁止条件：演示条件 3" in assessment["benefitSummary"]
    assert "未满足：演示条件 3" not in assessment["benefitSummary"]


def test_summary_separates_insufficient_evidence_from_not_satisfied(client, repository):
    from uuid import uuid4

    from app.schemas import PolicyOutcome

    policy = published_draft(expressions=[INCOME_GATE, INDUSTRY_GATE])
    income_gate, prohibition = policy.criteria
    span = income_gate.source_spans[0]
    outcome = PolicyOutcome.model_validate(
        {
            "outcomeId": str(uuid4()),
            "title": "资料不足但有禁止情形",
            "description": "必要条件缺资料，禁止条件已触发",
            "outcomeType": "other",
            "when": {
                "all": [str(income_gate.id)],
                "any": [],
                "none": [str(prohibition.id)],
            },
            "sourceSpans": [span.model_dump(by_alias=True)],
            "reviewFinding": "none",
            "validationStatus": "passed",
        }
    )
    policy = policy.model_copy(update={"outcomes": [outcome]})
    repository.drafts.append(policy)
    # 收入未知（资料不足）；行业 C39 满足禁止条款。
    enterprise = create_enterprise(client, industry="C39")

    run = create_run(client, enterprise["id"], [str(policy.id)])

    assessment = run["assessments"][0]
    [result] = assessment["outcomes"]
    assert result["status"] == "not_matched"
    assert "还缺资料：演示条件 1" in assessment["benefitSummary"]
    assert "已触发禁止条件：演示条件 2" in assessment["benefitSummary"]
    assert "未满足：演示条件 1" not in assessment["benefitSummary"]
