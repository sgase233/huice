"""政策待遇出口的条件组合求值：all / any / none 与四态传播。"""

from __future__ import annotations

from uuid import uuid4

from app.domain.rules import (
    CONFLICT,
    INSUFFICIENT,
    NOT_SATISFIED,
    SATISFIED,
    CriterionEvaluation,
    evaluate_outcome,
)


def _criterion(result: str) -> CriterionEvaluation:
    return CriterionEvaluation(
        criterion_id=uuid4(),
        result=result,
        reason="测试",
        fact_refs=[],
        missing=[],
    )


def _status(when: dict, criteria: list[CriterionEvaluation]) -> str:
    return evaluate_outcome(
        outcome_id=uuid4(), when=when, criterion_results=criteria
    ).status


def test_all_requires_every_criterion():
    a, b = _criterion(SATISFIED), _criterion(SATISFIED)
    assert _status({"all": [a.criterion_id, b.criterion_id]}, [a, b]) == "matched"

    b = _criterion(NOT_SATISFIED)
    assert _status({"all": [a.criterion_id, b.criterion_id]}, [a, b]) == "not_matched"


def test_any_is_satisfied_by_one_branch():
    a, b = _criterion(NOT_SATISFIED), _criterion(SATISFIED)
    assert _status({"any": [a.criterion_id, b.criterion_id]}, [a, b]) == "matched"


def test_none_requires_every_criterion_not_satisfied():
    a, b = _criterion(NOT_SATISFIED), _criterion(NOT_SATISFIED)
    assert _status({"none": [a.criterion_id, b.criterion_id]}, [a, b]) == "matched"

    b = _criterion(SATISFIED)
    assert _status({"none": [a.criterion_id, b.criterion_id]}, [a, b]) == "not_matched"


def test_unknown_and_conflict_propagate():
    a, b = _criterion(SATISFIED), _criterion(INSUFFICIENT)
    assert _status({"all": [a.criterion_id, b.criterion_id]}, [a, b]) == "insufficient_evidence"

    b = _criterion(CONFLICT)
    assert _status({"all": [a.criterion_id, b.criterion_id]}, [a, b]) == "conflict"


def test_any_with_one_known_satisfied_wins_over_unknown():
    a, b = _criterion(SATISFIED), _criterion(INSUFFICIENT)
    assert _status({"any": [a.criterion_id, b.criterion_id]}, [a, b]) == "matched"


def test_any_conflict_takes_precedence_over_satisfied():
    a, b = _criterion(SATISFIED), _criterion(CONFLICT)
    assert _status({"any": [a.criterion_id, b.criterion_id]}, [a, b]) == "conflict"

    a, b = _criterion(INSUFFICIENT), _criterion(CONFLICT)
    assert _status({"any": [a.criterion_id, b.criterion_id]}, [a, b]) == "conflict"


def test_common_prerequisite_failure_blocks_the_outcome():
    prerequisite, branch_a, branch_b = (
        _criterion(NOT_SATISFIED),
        _criterion(SATISFIED),
        _criterion(SATISFIED),
    )
    when = {
        "all": [prerequisite.criterion_id],
        "any": [branch_a.criterion_id, branch_b.criterion_id],
        "none": [],
    }
    assert _status(when, [prerequisite, branch_a, branch_b]) == "not_matched"


def test_an_outcome_without_conditions_is_not_matched():
    assert _status({}, []) == "insufficient_evidence"


def test_a_closed_policy_keeps_the_closed_notice_in_the_summary():
    from app.agents.orchestrator import _benefit_summary
    from app.schemas import OutcomeAssessment

    item = OutcomeAssessment(
        outcome_id=uuid4(),
        title="演示待遇",
        description="演示",
        outcome_type="other",
        status="matched",
        relationship="unspecified",
        conditions=[],
        fact_refs=[],
        missing=[],
        evidence_refs=[],
    )

    summary = _benefit_summary([item], closed=True)

    assert summary is not None
    assert "已关闭" in summary
    assert "仅供历史核对" in summary


def test_blocking_conditions_follow_the_combination_semantics():
    from types import SimpleNamespace

    from app.agents.orchestrator import _blocking_criterion_ids

    a, b, c = _criterion(NOT_SATISFIED), _criterion(SATISFIED), _criterion(SATISFIED)
    when = SimpleNamespace(
        all=[],
        any=[a.criterion_id, b.criterion_id],
        none=[c.criterion_id],
    )
    assert _blocking_criterion_ids(when, [a, b, c]) == [c.criterion_id]
