"""候选阶段的「机器初稿」兜底（E2 / DISC-07 之前的一步）。

规则抽取一条都没命中时，候选不再直接落 ``extraction_failed``，而是按句式挑出原句、
生成 ``manual_review`` 条件，落在 ``pending_review`` 等人工确认。这里断言三件事：

1. 顺序：能命中规则时**不走**兜底；
2. 诚实：兜底条件的表达式只有 ``manual_review``，引文逐字来自正文；
3. 不硬凑：正文里没有任何可定位句式时，仍然是 ``extraction_failed``。
"""

from __future__ import annotations

from uuid import uuid4

from app.discovery.extraction import CODE_NO_CRITERIA, extract_candidate

URL = "https://www.most.gov.cn/example/t20260101_1.html"

POLICY_TEXT = (
    "关于支持科技型中小企业研发的通知\n"
    "本通知适用于在深圳市注册的科技型中小企业，有效期自2026年1月1日起至2026年12月31日。\n"
    "上年度研发费用总额不低于100万元的企业，可申请一次性补助。\n"
)


def _run(text: str):
    return extract_candidate(
        candidate_id=uuid4(),
        source_url=URL,
        text=text,
        llm=None,  # fixture：走规则抽取，不联网
    )


def test_a_policy_without_rule_hits_becomes_a_reviewable_draft():
    outcome = _run(POLICY_TEXT)

    assert outcome.status == "pending_review"
    assert outcome.criteria, "兜底应至少给出一条可核对的初稿"
    assert outcome.extraction is not None
    assert outcome.extraction["mode"] == "rule_fallback"

    body = POLICY_TEXT
    for criterion in outcome.criteria:
        # 表达式只允许「人工核查」：服务端不假装读懂了政策。
        assert criterion["expression"] == {
            "op": "manual_review",
            "reason": criterion["expression"]["reason"],
        }
        # 引文必须是正文里逐字出现的句子，且校验通过（不是编造的依据）。
        assert criterion["validationStatus"] != "failed"
        for span in criterion["sourceSpans"]:
            assert span["quote"] in body


def test_the_fallback_is_capped_so_the_draft_stays_reviewable():
    repeated = "。".join(["本通知适用于制造业企业"] * 10) + "。"
    outcome = _run(repeated)

    assert outcome.status == "pending_review"
    assert 1 <= len(outcome.criteria) <= 3


def test_text_without_any_locatable_sentence_still_fails_honestly():
    outcome = _run("某某委员会公告\n特此通知。\n")

    assert outcome.status == "extraction_failed"
    assert outcome.extraction is not None
    assert outcome.extraction["failureCode"] == CODE_NO_CRITERIA
