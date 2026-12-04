"""让模型从一段文字里挑画像字段——**只当建议，不是结论**。

与规则层的关系：

- 模型负责「看懂自由表述」（规则只认固定句式）；
- 但模型给出的一切都要过四道校验：字段在内、单位匹配、期间可解析、**引文逐字出现在原文**；
- 任何一条不过、或模型超时/返回垃圾，就整条丢弃并退回规则层——不返回半成品草稿。

输出契约（模型必须按这个形状回 JSON）：

    {"items": [{"key": "rdExpense", "value": "120000.00", "unit": "CNY",
                "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
                "quote": "2026 年研发费用 12 万元"}]}
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

from decimal import Decimal, InvalidOperation

from ..domain.fact_labels import FACT_LABELS, UNIT_LABELS
from ..domain.rules import FACT_UNITS

#: 允许模型输出的单位（与 FactUnit 一致）。
_ALLOWED_UNITS = set(UNIT_LABELS)

#: 字段字典以中文名 + 键的形式给模型，避免它自己发明键。
_DICTIONARY = "、".join(f"{key}（{label}）" for key, label in FACT_LABELS.items())

SYSTEM_PROMPT = f"""你是企业画像整理助手。从用户文字里找出可以填入画像的字段，只输出 JSON。

可用字段（键（中文名））：{_DICTIONARY}

规则：
1. 只输出 {{\"items\": [...]}}，不要解释、不要 markdown 代码块；
2. 每项必须含 key、value、unit、period、quote：
   - value：金额写成十进制字符串（如 \"120000.00\"），布尔写 true/false，代码/日期按原样；
   - unit：CNY / person / ratio / code / date / boolean 之一；
   - period：{{\"startDate\": \"YYYY-MM-DD\", \"endDate\": \"YYYY-MM-DD\"}}，年份明确时按全年；
   - quote：**必须逐字复制用户原文里的一整句**，不要改写、不要拼接；
3. 没有明确期间就不要猜（宁可不给该项），金额与期间必须来自原文；
4. 不要输出画像里没有的字段。
"""


@dataclass(frozen=True, slots=True)
class ModelCandidate:
    key: str
    value: Any
    unit: str
    start: date
    end: date
    quote: str


@dataclass(frozen=True, slots=True)
class ModelUsageLike:
    """与 ``LlmResult`` 的计数字段对齐，避免把整个结果对象传来传去。"""

    prompt_tokens: int
    completion_tokens: int
    tokens_unknown: bool = False
    elapsed_ms: int = 0


@dataclass(frozen=True, slots=True)
class ModelExtraction:
    candidates: tuple[ModelCandidate, ...]
    usage: ModelUsageLike | None = None


class ModelExtractionError(Exception):
    """模型输出不可用（JSON 坏了、字段不合法、引文找不到）。调用方退回规则层。

    ``usage`` 仍然带上：这次调用**已经发生并产生费用**，账要记，不能因为输出不合规就漏账。
    """

    def __init__(self, kind: str, usage: "ModelUsageLike | None" = None) -> None:
        super().__init__(kind)
        self.kind = kind
        self.usage = usage


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def _parse_json(text: str) -> dict[str, Any]:
    body = text.strip()
    fenced = _FENCE.search(body)
    if fenced:
        body = fenced.group(1).strip()
    start = body.find("{")
    end = body.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ModelExtractionError("no json")
    try:
        payload = json.loads(body[start : end + 1])
    except ValueError:
        raise ModelExtractionError("bad json") from None
    if not isinstance(payload, dict):
        raise ModelExtractionError("not object")
    return payload


def _normalise_via_profile(
    key: str, value: Any, unit: str, start: date, end: date
) -> Any:
    """用**画像写入的同一套规则**校验并规范化模型给的值。

    自己写一套「看起来像数字」的判断会漏掉边界：``NaN``/``Infinity`` 能通过
    ``Decimal(...)``、``-30`` 与 ``1.5`` 也像人数。这里直接调 ``normalize_fact_update``，
    非法组合一律转到 ``ModelExtractionError``，由调用方退回规则（M2 在 #92 复审 P2）。
    """

    from ..agents.profile import fact_value_text, normalize_fact_update
    from ..errors import ApiProblem
    from ..schemas import FactUpdate, Period as WirePeriod

    # 模型可能给 JSON 数字；画像是「字符串/布尔」，先按十进制字符串喂给同一套规则，
    # 由它来判断是否合法（NaN/Infinity/-30/1.5 都会在那里被拒）。
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        value = str(value)

    # 人数必须是整数：画像是十进制字符串，1.5 个人没有意义（M2 在 #92 复审 P2）。
    if unit == "person":
        try:
            number = Decimal(str(value))
        except (InvalidOperation, ValueError):
            raise ModelExtractionError("invalid value") from None
        if not number.is_finite() or number != number.to_integral_value():
            raise ModelExtractionError("invalid value")

    try:
        fact = normalize_fact_update(
            key=key,
            update=FactUpdate(
                value=value,
                unit=unit,  # type: ignore[arg-type]
                period=WirePeriod(start_date=start, end_date=end),
                source="user_input",
            ),
            profile_period=(start, end),
        )
    except (ApiProblem, InvalidOperation, ValueError, TypeError):
        raise ModelExtractionError("invalid value") from None
    return fact_value_text(fact.value, unit=fact.unit)


def _parse_period(raw: Any) -> tuple[date, date]:
    if not isinstance(raw, dict):
        raise ModelExtractionError("bad period")
    try:
        start = date.fromisoformat(str(raw.get("startDate")))
        end = date.fromisoformat(str(raw.get("endDate")))
    except ValueError:
        raise ModelExtractionError("bad period") from None
    if start > end:
        raise ModelExtractionError("bad period")
    return start, end


def _validated(payload: dict[str, Any], source: str) -> list[ModelCandidate]:
    items = payload.get("items")
    if not isinstance(items, list):
        raise ModelExtractionError("items missing")
    result: list[ModelCandidate] = []
    for item in items:
        if not isinstance(item, dict):
            raise ModelExtractionError("item not object")
        key = item.get("key")
        unit = item.get("unit")
        quote = item.get("quote")
        value = item.get("value")
        # 先校验类型：模型可能把 key 写成数组，`in` 会抛 TypeError 而不是走回退。
        if not isinstance(key, str) or not isinstance(unit, str):
            raise ModelExtractionError("bad types")
        if key not in FACT_LABELS or unit not in _ALLOWED_UNITS:
            raise ModelExtractionError("unknown key or unit")
        # 单位必须与字段字典一致：人数给 CNY 时就该退回规则，不能生成「30 元」的草稿。
        expected_unit = FACT_UNITS.get(key)
        if expected_unit is not None and expected_unit != unit:
            raise ModelExtractionError("unit mismatch")
        if not isinstance(quote, str) or not quote.strip() or quote not in source:
            # 引文必须逐字可查：模型改写措辞就退回规则层，绝不放行
            raise ModelExtractionError("quote not verbatim")
        if value is None or value == "":
            raise ModelExtractionError("empty value")
        start, end = _parse_period(item.get("period"))
        value = _normalise_via_profile(key, value, unit, start, end)
        result.append(
            ModelCandidate(
                key=key, value=value, unit=unit, start=start, end=end, quote=quote.strip()
            )
        )
    if not result:
        raise ModelExtractionError("no items")
    return result


CHAT_SYSTEM_PROMPT = """你是「惠策协同」的企业政策核对助手，面向深圳的合成企业。
只在以下范围内回答：怎么维护企业画像、怎么用「@惠说惠做」整理画像、工作台里已发布政策怎么看、
需要补哪些材料、以及这个工具能做什么。
要求：中文、简短（不超过 120 字）；不编造政策条款、金额或期限，不确定就说需要人工核对；
不承诺申报结果。"""


def chat_reply(
    llm: Any, messages: list[Any], question: str
) -> "tuple[str | None, ModelUsageLike | None]":
    """普通对话：让模型按用户的问题作答；模型不可用或回答为空时返回 ``None``。

    与字段抽取分开：抽取走结构化校验，聊天只产出文字；失败时由调用方给本地兜底话术。
    """

    from ..errors import ApiProblem

    lines = [
        ("用户" if getattr(item, "role", "user") == "user" else "助手") + "：" + item.text
        for item in messages[-6:]
    ]
    transcript = chr(10).join(lines)
    user = (
        "对话背景：" + chr(10) + transcript + chr(10) * 2 + "用户这次说：" + question
        if transcript
        else question
    )
    started = time.monotonic()
    try:
        result = llm.complete(system=CHAT_SYSTEM_PROMPT, user=user, max_tokens=300)
    except ApiProblem:
        return None, ModelUsageLike(0, 0, tokens_unknown=True, elapsed_ms=int(
            (time.monotonic() - started) * 1000
        ))
    usage = ModelUsageLike(
        prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
        tokens_unknown=not getattr(result, "usage_known", True),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
    text = (getattr(result, "text", "") or "").strip()
    return (text or None), usage


def extract_with_model(llm: Any, source: str) -> ModelExtraction:
    """调用一次模型；任何不合规都抛 ``ModelExtractionError``（调用方退回规则）。"""

    from ..errors import ApiProblem
    from ..integrations.llm import MODEL_UNAVAILABLE_MESSAGE  # noqa: F401 - 保持错误码一致

    started = time.monotonic()
    try:
        result = llm.complete(system=SYSTEM_PROMPT, user=source, max_tokens=800)
    except ApiProblem:
        raise ModelExtractionError(
            "model unavailable",
            ModelUsageLike(0, 0, tokens_unknown=True, elapsed_ms=int((time.monotonic() - started) * 1000)),
        ) from None

    usage = ModelUsageLike(
        prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
        tokens_unknown=not getattr(result, "usage_known", True),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )
    try:
        payload = _parse_json(result.text)
        candidates = _validated(payload, source)
    except TypeError:
        raise ModelExtractionError("bad types", usage) from None
    except ModelExtractionError as error:
        # 把用量挂回异常：这次调用已经花了钱，账要记。
        raise ModelExtractionError(error.kind, usage) from None
    return ModelExtraction(candidates=tuple(candidates), usage=usage)
