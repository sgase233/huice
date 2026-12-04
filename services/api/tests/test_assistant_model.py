"""模型抽取层：四道校验与退回规则（用假模型，不联网）。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.assistant.model import ModelExtractionError, extract_with_model
from app.assistant.service import ConversationMessage, build_reply

SOURCE = "2026 年研发费用 12 万元，营业收入 300 万元。"


def _llm(payload: str, mode: str = "deepseek"):
    class FakeLlm:
        def __init__(self) -> None:
            self.mode = mode
            self.model_name = "fake"

        def complete(self, *, system, user, max_tokens):  # noqa: ANN001
            return SimpleNamespace(
                text=payload,
                model="fake",
                prompt_tokens=11,
                completion_tokens=7,
                elapsed_ms=1,
            )

    return FakeLlm()


def _payload(**overrides) -> str:
    item = {
        "key": "rdExpense",
        "value": "120000.00",
        "unit": "CNY",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026 年研发费用 12 万元",
    }
    item.update(overrides)
    return json.dumps({"items": [item]}, ensure_ascii=False)


def test_a_valid_model_answer_is_accepted_with_usage():
    extraction = extract_with_model(_llm(_payload()), SOURCE)

    [candidate] = extraction.candidates
    assert candidate.key == "rdExpense"
    assert candidate.quote in SOURCE
    assert extraction.usage.prompt_tokens == 11


def test_a_paraphrased_quote_is_rejected():
    with pytest_raises():
        extract_with_model(_llm(_payload(quote="研发费用为 12 万元")), SOURCE)


def test_an_unknown_key_is_rejected():
    with pytest_raises():
        extract_with_model(_llm(_payload(key="rdExpenses")), SOURCE)


def test_garbage_output_is_rejected():
    with pytest_raises():
        extract_with_model(_llm("这不是 JSON"), SOURCE)


def test_the_draft_uses_model_period_and_records_usage():
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={},
        llm=_llm(_payload()),
    )

    assert reply.kind == "profile_draft"
    [item] = reply.items
    assert item.value == "120000.00"
    assert item.period.start_date.isoformat() == "2026-01-01"
    assert item.evidence[0].message_id == "c1"
    assert reply.usage is not None and reply.usage.mode == "deepseek"


def test_an_invalid_model_answer_falls_back_to_rules():
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={},
        llm=_llm(_payload(quote="改写过的一句话")),
    )

    # 规则层仍然读得出两项金额；模型这次调用已经发生，用量要回传
    assert reply.kind == "profile_draft"
    assert {item.key for item in reply.items} == {"rdExpense", "revenue"}
    assert reply.usage is not None and reply.usage.mode == "deepseek"


class pytest_raises:
    """极简上下文管理器：断言抛 ``ModelExtractionError``。"""

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        assert exc_type is ModelExtractionError, f"期望 ModelExtractionError，实际 {exc_type}"
        return True

def test_model_units_are_not_rewritten_to_currency():
    """模型说人数是 person，草稿就必须是 person——不能被统一改成 CNY。"""

    payload = json.dumps(
        {
            "items": [
                {
                    "key": "employeeCountEnd",
                    "value": "30",
                    "unit": "person",
                    "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                    "quote": "2026 年员工人数为 30 人",
                }
            ]
        },
        ensure_ascii=False,
    )
    source = "2026 年员工人数为 30 人"
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=source)],
        current_values={},
        llm=_llm(payload),
    )

    [item] = reply.items
    assert item.unit == "person"
    assert item.value == "30"


def test_usage_is_kept_when_the_model_answer_is_rejected():
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={},
        llm=_llm(_payload(quote="改写过的引文")),
    )

    # 回退到规则，但这次调用已经发生：用量仍要回传
    assert reply.kind == "profile_draft"
    assert reply.usage is not None
    assert reply.usage.input_tokens == 11

def test_a_unit_that_does_not_match_the_field_is_rejected():
    """人数用 CNY 是非法组合，必须退回规则，而不是生成「30 元」。"""

    payload = json.dumps(
        {
            "items": [
                {
                    "key": "employeeCountEnd",
                    "value": "30",
                    "unit": "CNY",
                    "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                    "quote": "2026 年员工人数为 30 人",
                }
            ]
        },
        ensure_ascii=False,
    )
    with pytest_raises():
        extract_with_model(_llm(payload), "2026 年员工人数为 30 人")


def test_model_numbers_are_canonicalised_for_the_field_unit():
    payload = json.dumps(
        {
            "items": [
                {
                    "key": "employeeCountEnd",
                    "value": 30,
                    "unit": "person",
                    "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                    "quote": "2026 年员工人数为 30 人",
                }
            ]
        },
        ensure_ascii=False,
    )
    extraction = extract_with_model(_llm(payload), "2026 年员工人数为 30 人")

    assert extraction.candidates[0].value == "30"

@pytest.mark.parametrize("value", ["NaN", "Infinity", "-30", "1.5"])
def test_invalid_person_values_fall_back_instead_of_crashing(value):
    """人数不接受 NaN/Infinity/负数/小数：一律作废，由调用方退回规则。"""

    payload = json.dumps(
        {
            "items": [
                {
                    "key": "employeeCountEnd",
                    "value": value,
                    "unit": "person",
                    "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                    "quote": "2026 年员工人数为 30 人",
                }
            ]
        },
        ensure_ascii=False,
    )
    with pytest_raises():
        extract_with_model(_llm(payload), "2026 年员工人数为 30 人")

@pytest.mark.parametrize("broken", [{"key": ["rdExpense"]}, {"unit": ["CNY"]}])
def test_non_string_model_fields_fall_back(broken):
    """key/unit 是数组时必须走回退，而不是抛 TypeError 打断请求。"""

    item = {
        "key": "rdExpense",
        "value": "120000.00",
        "unit": "CNY",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026 年研发费用 12 万元",
    }
    item.update(broken)
    payload = json.dumps({"items": [item]}, ensure_ascii=False)

    with pytest_raises():
        extract_with_model(_llm(payload), SOURCE)

class ChatLlm:
    mode = "deepseek"
    model_name = "deepseek-chat"

    def __init__(self, answer: str) -> None:
        self.answer = answer
        self.prompts: list[str] = []

    def complete(self, *, system, user, max_tokens):
        self.prompts.append(user)
        return SimpleNamespace(
            text=self.answer,
            model="deepseek-chat",
            prompt_tokens=20,
            completion_tokens=15,
            elapsed_ms=3,
        )


def test_a_normal_question_is_answered_by_the_model():
    reply = build_reply(
        text="你好，请问你能帮我做什么？",
        messages=[],
        current_values={},
        llm=ChatLlm("我可以帮你整理企业画像、查看政策要求，并提示还缺哪些材料。"),
    )

    assert reply.kind == "reply"
    assert "整理企业画像" in reply.text
    assert reply.usage is not None and reply.usage.mode == "deepseek"


def test_a_follow_up_question_carries_the_earlier_context():
    llm = ChatLlm("可以，先说企业名称和年度。")
    build_reply(
        text="你好，请问你能帮我做什么？",
        messages=[],
        current_values={},
        llm=llm,
    )
    build_reply(
        text="那我要从哪开始？",
        messages=[
            ConversationMessage(id="c1", text="你好，请问你能帮我做什么？"),
        ],
        current_values={},
        llm=llm,
    )

    assert "用户：你好，请问你能帮我做什么？" in llm.prompts[-1]
    assert "那我要从哪开始？" in llm.prompts[-1]


def test_a_follow_up_sees_the_previous_assistant_answer():
    """「刚才第二项怎么准备」要能对上助手上一轮说了什么（M2 在 #92 复审 P1）。"""

    llm = ChatLlm("第一项是立项决议，第二项是研发费用辅助账。")
    reply = build_reply(
        text="刚才第二项怎么准备？",
        messages=[ConversationMessage(id="c2", text="刚才第二项怎么准备？")],
        current_values={},
        llm=llm,
        conversation=[
            ConversationMessage(id="c1", text="我要准备什么材料？"),
            ConversationMessage(
                id="c1-reply",
                text="第一项是立项决议，第二项是研发费用辅助账。",
                role="assistant",
            ),
        ],
    )

    assert "助手：第一项是立项决议，第二项是研发费用辅助账。" in llm.prompts[-1]


def test_a_question_after_a_recorded_fact_still_reaches_the_model():
    """先说画像信息、再提问：历史字段不能把提问变成「已记录」（M2 在 #92 复审 P1）。"""

    llm = ChatLlm("准备研发费用辅助账、立项决议和费用明细。")
    reply = build_reply(
        text="我该准备什么材料？",
        messages=[
            ConversationMessage(id="c1", text="2026年研发费用12万元"),
            ConversationMessage(id="c2", text="我该准备什么材料？"),
        ],
        current_values={},
        llm=llm,
        current_message_id="c2",
    )

    assert "已记录" not in reply.text
    assert "辅助账" in reply.text


def test_answering_the_pending_year_still_acknowledges():
    """补上年度的那一轮仍按「已记录」处理，不会被误判成普通提问。"""

    reply = build_reply(
        text="2026年",
        messages=[
            ConversationMessage(id="c1", text="研发费用 12 万元"),
            ConversationMessage(id="c2", text="2026年"),
        ],
        current_values={},
        current_message_id="c2",
    )

    assert reply.kind == "reply"
    assert "已记录研发费用" in reply.text


class TwoCallLlm:
    """同一轮里先做字段抽取（失败），再做普通对话。"""

    mode = "deepseek"
    model_name = "deepseek-chat"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, *, system, user, max_tokens):
        self.calls += 1
        if "只输出 JSON" in system:
            return SimpleNamespace(
                text="not json",
                model="deepseek-chat",
                prompt_tokens=100,
                completion_tokens=10,
                elapsed_ms=2,
            )
        return SimpleNamespace(
            text="这是回答。",
            model="deepseek-chat",
            prompt_tokens=100,
            completion_tokens=50,
            elapsed_ms=5,
        )


def test_two_model_calls_in_one_turn_are_recorded_together():
    reply = build_reply(
        text="你好",
        messages=[ConversationMessage(id="c1", text="你好")],
        current_values={},
        llm=TwoCallLlm(),
        current_message_id="c1",
    )

    assert reply.text == "这是回答。"
    assert reply.usage is not None
    assert reply.usage.input_tokens == 200
    assert reply.usage.output_tokens == 60


class ToolLlm:
    """按「工具说明书」协议回包：clarify 或 build_profile_draft。"""

    mode = "deepseek"
    model_name = "deepseek-chat"

    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.system_prompts: list[str] = []
        self.user_prompts: list[str] = []

    def complete(self, *, system, user, max_tokens):
        self.system_prompts.append(system)
        self.user_prompts.append(user)
        return SimpleNamespace(
            text=self.payload,
            model="deepseek-chat",
            prompt_tokens=9,
            completion_tokens=4,
            elapsed_ms=1,
        )


def test_the_agent_asks_before_building_a_draft():
    """信息不齐时模型用 clarify 追问，不调用草稿工具（MCP 式流程）。"""

    llm = ToolLlm('{"action": "clarify", "question": "研发费用属于哪个年度？"}')
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text="研发费用 12 万元")],
        current_values={},
        llm=llm,
    )

    assert reply.kind == "clarification"
    assert reply.questions == ["研发费用属于哪个年度？"]
    assert reply.items == []
    assert "build_profile_draft" in llm.system_prompts[0]
    assert reply.usage is not None and reply.usage.input_tokens == 9


def test_the_agent_builds_the_draft_through_the_tool():
    payload = json.dumps(
        {
            "action": "build_profile_draft",
            "arguments": {
                "items": [
                    {
                        "key": "rdExpense",
                        "value": "120000.00",
                        "unit": "CNY",
                        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                        "quote": "2026 年研发费用 12 万元",
                    }
                ]
            },
        },
        ensure_ascii=False,
    )
    llm = ToolLlm(payload)
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={("rdExpense", "2026-01-01"): "100000.00"},
        llm=llm,
        conversation=[
            ConversationMessage(id="c0", text="我要整理画像"),
            ConversationMessage(id="c0-reply", text="好的，请发送 @惠说惠做。", role="assistant"),
        ],
    )

    assert reply.kind == "profile_draft"
    [item] = reply.items
    assert item.key == "rdExpense"
    assert item.value == "120000.00"
    assert item.current_value == "100000.00"
    assert item.evidence[0].message_id == "c1"
    # 说明书与预算内的用户原话一起给到模型
    assert "对话内容：" in llm.user_prompts[0]
    assert "用户：" + SOURCE in llm.user_prompts[0]


def test_the_agent_prompt_includes_uploaded_material():
    """模型要能看到附件正文，才能从材料里取字段与逐字引文。"""

    from app.assistant.service import FilePage

    page = FilePage(
        file_id="11111111-1111-4111-8111-111111111111",
        name="财报.pdf",
        page=2,
        text="2026 年研发费用 12 万元",
        order=1,
    )
    llm = ToolLlm('{"action": "clarify", "question": "还需要补充什么？"}')
    build_reply(
        text="@惠说惠做",
        messages=[],
        current_values={},
        file_pages=[page],
        llm=llm,
    )

    assert "材料：" in llm.user_prompts[0]
    assert "[财报.pdf 第2页] 2026 年研发费用 12 万元" in llm.user_prompts[0]


def test_an_invalid_tool_payload_falls_back_to_the_rules():
    payload = json.dumps(
        {
            "action": "build_profile_draft",
            "items": [
                {
                    "key": "rdExpense",
                    "value": "120000.00",
                    "unit": "CNY",
                    "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                    "quote": "改写过的引文",
                }
            ],
        },
        ensure_ascii=False,
    )
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={},
        llm=ToolLlm(payload),
    )

    # 引文校验失败：退回规则，但这次调用已经发生，用量要回传
    assert reply.kind == "profile_draft"
    assert {item.key for item in reply.items} == {"rdExpense", "revenue"}
    assert reply.usage is not None and reply.usage.input_tokens == 9


def test_a_wrong_value_from_the_model_falls_back_to_the_rules():
    """模型给的金额/年度与原文矛盾时，工具拒绝，按原文规则重新出草稿。"""

    payload = json.dumps(
        {
            "action": "build_profile_draft",
            "arguments": {
                "items": [
                    {
                        "key": "rdExpense",
                        "value": "990000.00",
                        "unit": "CNY",
                        "period": {"startDate": "2025-01-01", "endDate": "2025-12-31"},
                        "quote": "2026 年研发费用 12 万元",
                    }
                ]
            },
        },
        ensure_ascii=False,
    )
    reply = build_reply(
        text="@惠说惠做",
        messages=[ConversationMessage(id="c1", text=SOURCE)],
        current_values={},
        llm=ToolLlm(payload),
    )

    assert reply.kind == "profile_draft"
    items = {item.key: item for item in reply.items}
    assert items["rdExpense"].value == "120000.00"
    assert items["rdExpense"].period.start_date.isoformat() == "2026-01-01"
    assert reply.usage is not None and reply.usage.input_tokens == 9


def test_the_agent_prompt_keeps_earlier_budgeted_messages():
    """先报事实、隔几句再 @ 整理：预算内的用户原话都要进提示词（M2 在 #92 复审 P1）。"""

    messages = [ConversationMessage(id="c0", text="2026年研发费用12万元")]
    messages += [ConversationMessage(id=f"c{i}", text=f"第{i}条闲聊") for i in range(1, 10)]
    llm = ToolLlm('{"action": "clarify", "question": "研发费用属于哪个年度？"}')
    build_reply(text="@惠说惠做", messages=messages, current_values={}, llm=llm)

    assert "2026年研发费用12万元" in llm.user_prompts[0]
    assert "第9条闲聊" in llm.user_prompts[0]


def test_a_truncated_context_is_reported_to_the_user():
    """超出预算被截断时，模型要知道、回复里也要有提示。"""

    messages = [ConversationMessage(id="c0", text="2026年研发费用12万元")]
    messages += [
        ConversationMessage(id=f"c{i}", text="这是一条用于占位的闲聊。") for i in range(1, 26)
    ]
    llm = ToolLlm('{"action": "clarify", "question": "请问研发费用是多少？"}')
    reply = build_reply(text="@惠说惠做", messages=messages, current_values={}, llm=llm)

    assert reply.kind == "clarification"
    assert reply.truncated is True
    assert "截断" in llm.user_prompts[0]
    assert "截断" in reply.text


def test_a_question_after_an_incomplete_fact_reaches_the_model():
    """历史里有缺年度的金额，也不能拦住普通提问（M2 在 #92 复审 P1）。"""

    llm = ChatLlm("我可以帮你整理企业画像、查看政策要求。")
    reply = build_reply(
        text="请问你能做什么？",
        messages=[
            ConversationMessage(id="c1", text="研发费用 12 万元"),
            ConversationMessage(id="c2", text="请问你能做什么？"),
        ],
        current_values={},
        llm=llm,
        current_message_id="c2",
    )

    assert reply.kind == "reply"
    assert "年度" not in reply.text
    assert "整理企业画像" in reply.text


def test_the_pending_year_can_still_be_recorded_after_a_question():
    reply = build_reply(
        text="2026年",
        messages=[
            ConversationMessage(id="c1", text="研发费用 12 万元"),
            ConversationMessage(id="c2", text="请问你能做什么？"),
            ConversationMessage(id="c3", text="2026年"),
        ],
        current_values={},
        current_message_id="c3",
    )

    assert reply.kind == "reply"
    assert "已记录研发费用" in reply.text


def test_unknown_usage_is_not_dropped_when_merging():
    from app.assistant.service import _merge_reply_usage
    from app.schemas import AssistantUsage

    merged = _merge_reply_usage(
        AssistantUsage(mode="deepseek", tokens_unknown=True),
        AssistantUsage(mode="deepseek", input_tokens=100, output_tokens=20),
    )

    assert merged is not None
    assert merged.tokens_unknown is True
    assert merged.input_tokens == 100
    assert merged.output_tokens == 20


def test_without_a_model_the_answer_says_what_it_can_and_cannot_do():
    reply = build_reply(
        text="你好，请问你能帮我做什么？",
        messages=[],
        current_values={},
        llm=None,
    )

    assert reply.kind == "reply"
    assert "企业政策核对助手" in reply.text
    assert "模型暂不可用" in reply.text
