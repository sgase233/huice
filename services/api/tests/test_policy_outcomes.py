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


def test_an_outcome_without_conditions_is_not_matched():
    assert _status({}, []) == "insufficient_evidence"


def test_benefit_model_polish_accepts_only_known_numbers():
    from types import SimpleNamespace

    from app.agents.orchestrator import _polish_benefit_summary

    summary = "可按规定申请「所得税优惠」，测算约 400000.00 元；以申报审核结果为准。"

    class Llm:
        mode = "deepseek"

        def __init__(self, text):
            self.text = text

        def complete(self, *, system, user, max_tokens):
            return SimpleNamespace(text=self.text, model="fake", prompt_tokens=1, completion_tokens=1, elapsed_ms=1, usage_known=True)

    accepted = "企业可按规定申请「所得税优惠」，测算约 400000.00 元，以申报审核结果为准。"
    assert (
        _polish_benefit_summary(Llm(accepted), summary, policy_id=uuid4(), version="v1")
        == accepted
    )

    invented = "企业可按规定申请「所得税优惠」，预计获得 900000.00 元，以申报审核结果为准。"
    assert (
        _polish_benefit_summary(Llm(invented), summary, policy_id=uuid4(), version="v1")
        == summary
    )
