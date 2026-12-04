"""惠说惠做的 MCP server（stdio，JSON-RPC 2.0）。

独立运行：

    cd services/api
    .venv/Scripts/python.exe -m app.mcp.server

单独起来之后可以被任何 MCP host（Claude Desktop、IDE 等）通过 stdio 连接；
后端自己也用 ``app.mcp.client`` 拉起它来执行工具调用。

只实现惠说惠做需要的子集：``initialize`` / ``tools/list`` / ``tools/call`` / ``ping``。
工具参数里的引文校验复用 ``app.assistant.model._validated``，保证 MCP 路径与规则路径
共用同一套「字段、单位、期间、逐字引文」四道校验。
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from decimal import Decimal, InvalidOperation

from ..assistant.model import ModelExtractionError, _validated
from ..domain.rules import FACT_UNITS

#: 金额类字段：值和年度必须能从来源原句里复核出来（M2 在 #92 复审 P1）。
_CNY_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "CNY")
#: 人数类字段：原文里的「N 人」是可直接复核的（M2 在 #92 复审 P1）。
_PERSON_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "person")
#: 布尔类字段：原文里的肯定/否定说法要能复核（M2 在 #92 复审 P1）。
_BOOLEAN_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "boolean")
#: 比例类字段：原文的百分比要能换算复核（画像里存小数，4% = 0.04）。
_RATIO_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "ratio")
#: 日期类字段：原文里的完整日期要能对得上（M2 在 #92 复审 P1）。
_DATE_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "date")

#: 完整日期：``2020-01-01`` 或 ``2020年1月1日``；只写年份不算可确认的日期。
_ISO_DATE_RE = re.compile(r"(20\d{2})-(\d{1,2})-(\d{1,2})")
_CN_DATE_RE = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")


#: 同一句里可能有多个数值：按分句 + 字段关键词 + 年份确定某个值属于哪个字段。
_PERSON_HINTS: tuple[str, ...] = (r"员工", r"职工", r"从业人数", r"期末员工")
_RATIO_HINTS: tuple[str, ...] = (
    r"研发费用.{0,12}(占|比重|比例)",
    r"研发投入.{0,12}(占|比重|比例)",
)


def _clause_values(
    text: str,
    hints: tuple[str, ...],
    pattern: re.Pattern,
    transform,
    fallback_year: int | None = None,
) -> list[tuple[int | None, object]]:
    """按「分句 → 字段关键词 → 年份」收集值，返回 ``(年份, 值)`` 列表。

    只在给定的 ``text``（模型引文）里找值，避免把别的句子的数字算进来；
    年份优先取分句里明确写的，其次取所在句子，最后用上下文年份 ``fallback_year``。
    """

    pairs: list[tuple[int | None, object]] = []
    current: int | None = fallback_year
    for sentence in re.split(r"[。；;\n]", text):
        stripped_sentence = _strip_dates(sentence)
        years = [int(m.group(1)) for m in _YEAR_RE.finditer(stripped_sentence)]
        sentence_year = years[-1] if years else current
        for clause in _CLAUSE_SPLIT.split(sentence):
            if not any(re.search(hint, clause) for hint in hints):
                continue
            clause_years = [
                int(m.group(1)) for m in _YEAR_RE.finditer(_strip_dates(clause))
            ]
            year = clause_years[-1] if clause_years else sentence_year
            for match in pattern.finditer(clause):
                pairs.append((year, transform(match)))
        if years:
            current = years[-1]
    return pairs


#: 同一句里可能有多条日期事实：按分句 + 字段关键词确定某个日期属于哪个字段。
#: 没有关键词可区分的分句不能把日期算给任何字段（M2 在 #92 复审 P1）。
_DATE_FIELD_HINTS: dict[str, tuple[str, ...]] = {
    "establishedDate": (r"成立", r"注册", r"设立", r"创立"),
    "specificMarketSince": (r"细分市场", r"开始经营", r"开始从事", r"进入.{0,6}细分市场"),
}
_CLAUSE_SPLIT = re.compile(r"[，,、；;。\n]")


def _date_spans(text: str) -> list[tuple[str, int, int]]:
    """完整日期及其在文本里的区间（统一成 ``YYYY-MM-DD``）。"""

    spans: list[tuple[str, int, int]] = []
    for pattern in (_ISO_DATE_RE, _CN_DATE_RE):
        for match in pattern.finditer(text):
            year, month, day = (int(part) for part in match.groups())
            try:
                iso = date(year, month, day).isoformat()
            except ValueError:
                continue
            spans.append((iso, match.start(), match.end()))
    return spans


def _confirmed_dates(text: str) -> set[str]:
    return {iso for iso, _, _ in _date_spans(text)}


def _strip_dates(text: str) -> str:
    """把完整日期抹掉，避免「2020年1月1日」里的 2020 被当成期间年份。"""

    chars = list(text)
    for _, start, end in _date_spans(text):
        for index in range(start, end):
            chars[index] = " "
    return "".join(chars)


def _dates_for_field(key: str, text: str) -> set[str]:
    """只保留与本字段关键词同分句的日期；无法归属的日期不算数。"""

    hints = _DATE_FIELD_HINTS.get(key)
    if not hints:
        return set()
    found: set[str] = set()
    for clause in _CLAUSE_SPLIT.split(text):
        if any(re.search(pattern, clause) for pattern in hints):
            found |= _confirmed_dates(clause)
    return found

#: 每个布尔字段的 (否定说法, 肯定说法, 是否先判否定)。
#: 「没有开展研发」里同时含「开展研发」，所以否定必须先判；「无不良记录」里含「不良记录」，
#: 信用记录反过来先判肯定。
_BOOLEAN_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...], bool]] = {
    "rdActivity": (
        (
            r"(没有|未|未曾|不曾|不|无)\s*(开展|从事|进行)\s*(研发|研究)",
            r"(没有|无)\s*研发活动",
        ),
        (r"(开展|从事|进行|有)\s*(了)?\s*(研发|研究)",),
        True,
    ),
    "rdAddDeductionClaimed": (
        (
            r"(未|没有|未曾|从未|不)\s*(申报|申请|享受)?\s*.{0,8}加计扣除",
        ),
        (r"(申报|申请|享受|已)\s*.{0,8}加计扣除",),
        True,
    ),
    "creditRecord": (
        (r"失信", r"不良(信用)?记录", r"(有|存在)\s*.{0,6}(失信|不良)"),
        (
            r"无\s*.{0,6}(失信|不良).{0,4}(记录|信息)?",
            r"(没有|无)\s*.{0,6}(失信|不良)",
            r"信用良好",
        ),
        False,
    ),
    "independentLegalEntity": (
        (r"非独立法人", r"不是独立法人", r"不具有?\s*独立法人", r"无\s*独立法人"),
        (r"独立法人",),
        True,
    ),
}


def _confirmed_boolean(key: str, text: str) -> bool | None:
    """从原句判断布尔字段的真假；判断不出来返回 ``None``（调用方拒绝该草稿）。"""

    rules = _BOOLEAN_RULES.get(key)
    if rules is None:
        return None
    negatives, positives, negative_first = rules

    def hit(patterns: tuple[str, ...]) -> bool:
        return any(re.search(pattern, text) for pattern in patterns)

    if negative_first:
        if hit(negatives):
            return False
        if hit(positives):
            return True
    else:
        if hit(positives):
            return True
        if hit(negatives):
            return False
    return None


def _boolean_values(
    text: str, key: str, fallback_year: int | None = None
) -> list[tuple[int | None, bool]]:
    """按分句 + 年份收集引文里的布尔值，避免不同年度/不同句子的说法互相覆盖。"""

    values: list[tuple[int | None, bool]] = []
    current: int | None = fallback_year
    for sentence in re.split(r"[。；;\n]", text):
        stripped_sentence = _strip_dates(sentence)
        years = [int(m.group(1)) for m in _YEAR_RE.finditer(stripped_sentence)]
        sentence_year = years[-1] if years else current
        for clause in _CLAUSE_SPLIT.split(sentence):
            truth = _confirmed_boolean(key, clause)
            if truth is None:
                continue
            clause_years = [
                int(m.group(1)) for m in _YEAR_RE.finditer(_strip_dates(clause))
            ]
            values.append((clause_years[-1] if clause_years else sentence_year, truth))
        if years:
            current = years[-1]
    return values


def _context_year(source: str, quote: str) -> int | None:
    """引文没写年份时，按会话顺序找它「最近一次提到的年份」。

    和规则层同一个口径：同一个句子里的年份优先，否则沿用前面最近提到的年份。
    找不到就返回 ``None``——期间无法确认，工具应拒绝该草稿（M2 在 #92 复审 P1）。
    """

    current: int | None = None
    seen: set[int | None] = set()
    matched = False
    for raw in re.split(r"[。；;\n]", source):
        sentence = raw.strip()
        if not sentence:
            continue
        # 日期值里的年份（2020年1月1日）不是期间，先抹掉再找期间年份
        years = [int(match.group(1)) for match in _YEAR_RE.finditer(_strip_dates(sentence))]
        if quote in sentence or sentence in quote:
            matched = True
            seen.add(years[-1] if years else current)
        if years:
            current = years[-1]

    if matched:
        # 同一引文出现多次且年份不一致：期间归属有歧义，退回让规则层按顺序处理
        if len(seen) == 1:
            return next(iter(seen))
        return None

    position = source.rfind(quote)
    if position >= 0:
        years = [
            int(match.group(1))
            for match in _YEAR_RE.finditer(_strip_dates(source[:position]))
        ]
        if years:
            return years[-1]
    return None


def _is_full_year(start, end, year: int) -> bool:
    return (start.year, start.month, start.day) == (year, 1, 1) and (
        end.year,
        end.month,
        end.day,
    ) == (year, 12, 31)

SERVER_NAME = "huice-assistant-tools"
SERVER_VERSION = "1.0.0"
PROTOCOL_VERSION = "2024-11-05"

_UNITS = ["CNY", "person", "ratio", "code", "date", "boolean"]

_DRAFT_TOOL = {
    "name": "build_profile_draft",
    "description": (
        "把用户已确认的企业画像字段整理成待保存草稿。"
        "仅当所有要入库的字段都含 key/value/unit/period/quote 时调用；"
        "quote 必须逐字摘自对话或上传材料的原文；缺年度时应改为向用户追问，不能猜。"
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "items": {
                "type": "array",
                "description": "待入库字段；每项都必须有逐字引文",
                "items": {
                    "type": "object",
                    "properties": {
                        "key": {
                            "type": "string",
                            "description": "画像字段键，必须来自后端给出的字段字典",
                        },
                        "value": {
                            "type": "string",
                            "description": "金额写成十进制字符串（如 120000.00），其余按原文",
                        },
                        "unit": {"type": "string", "enum": _UNITS},
                        "period": {
                            "type": "object",
                            "properties": {
                                "startDate": {"type": "string"},
                                "endDate": {"type": "string"},
                            },
                            "required": ["startDate", "endDate"],
                        },
                        "quote": {
                            "type": "string",
                            "description": "逐字复制的原文句子",
                        },
                    },
                    "required": ["key", "value", "unit", "period", "quote"],
                },
            },
            "source": {
                "type": "string",
                "description": "对话与材料原文，供逐字校验引文；由 host 注入，模型不需要填",
            },
        },
        "required": ["items", "source"],
    },
}

TOOLS = [_DRAFT_TOOL]


class ToolError(Exception):
    """工具执行失败（参数/校验问题）；按 MCP 规范放在 result.isError 里返回。"""


#: 引文/来源里出现的年度；只用于「模型给的期间是否与原文一致」的复核。
_YEAR_RE = re.compile(r"(20\d{2})\s*年")


def _check_against_source(candidates, source: str) -> None:
    """模型给的金额/年度必须能从来源原句里复核出来（M2 在 #92 复审 P1）。

    规则层对同一段来源跑一遍 ``analyse``，用它已经能做对的「金额换算 + 年度归属」做基准：

    - 规则层对同一字段、同一句话给出过候选时，值以它为准（所有单位都适用）；
    - 金额类字段找不到规则候选就拒绝——原文里没有可换算的金额，无法确认；
    - 人数按原文「N 人」复核，行业按行业表复核，布尔按原文的肯定/否定说法复核，
      比例按百分比换算复核，日期要求原文出现同一个完整日期；无法确认时不放行；
    - 期间与规则层确认过的**完整起止日期**比较；只写了年度时必须是整年
      （不能用 2026-06 的区间冒充 2026 年度事实，M2 在 #92 复审 P2）；
    - 引文没写年份时，用会话顺序里最近提到的年份确认期间；连上下文都没有年份就拒绝
      （M2 在 #92 复审 P1）。
    """

    from ..assistant.service import ConversationMessage, analyse
    from ..domain.industry_codes import search as search_industry

    expected = analyse([ConversationMessage(id="__mcp_source__", text=source)]).candidates
    for item in candidates:
        related = [
            candidate
            for candidate in expected
            if candidate.key == item.key
            and (candidate.quote in item.quote or item.quote in candidate.quote)
        ]
        reference = related[-1] if related else None
        context_year = _context_year(source, item.quote)

        if reference is not None:
            if str(reference.value) != str(item.value):
                raise ToolError("value_mismatch")
        elif item.key in _CNY_KEYS:
            raise ToolError("value_not_confirmed")
        elif item.key in _PERSON_KEYS:
            pairs = _clause_values(
                item.quote,
                _PERSON_HINTS,
                re.compile(r"(\d+)\s*人"),
                lambda match: int(match.group(1)),
                fallback_year=context_year,
            )
            matching = [value for year, value in pairs if year == item.start.year]
            if len(matching) != 1:
                raise ToolError("value_not_confirmed")
            try:
                given = int(str(item.value))
            except ValueError:
                raise ToolError("value_not_confirmed") from None
            if given != matching[0]:
                raise ToolError("value_mismatch")
        elif item.key == "industry":
            hits = search_industry(item.quote, limit=2)
            if len(hits) != 1:
                raise ToolError("value_not_confirmed")
            if hits[0].composite_code != str(item.value):
                raise ToolError("value_mismatch")
        elif item.key == "region":
            # 没有行政区划对照表：原文没写码就无法确认，不能拿模型猜的码入库
            match = re.search(r"(?<!\d)(\d{6})(?!\d)", item.quote)
            if match is None:
                raise ToolError("value_not_confirmed")
            if match.group(1) != str(item.value):
                raise ToolError("value_mismatch")
        elif item.key in _BOOLEAN_KEYS:
            if not isinstance(item.value, bool):
                raise ToolError("value_not_confirmed")
            pairs = _boolean_values(item.quote, item.key, context_year)
            matching = [value for year, value in pairs if year == item.start.year]
            if len(matching) != 1:
                raise ToolError("value_not_confirmed")
            if matching[0] is not item.value:
                raise ToolError("value_mismatch")
        elif item.key in _RATIO_KEYS:
            pairs = _clause_values(
                item.quote,
                _RATIO_HINTS,
                re.compile(r"(\d+(?:\.\d+)?)\s*%"),
                lambda match: Decimal(match.group(1)) / Decimal(100),
                fallback_year=context_year,
            )
            matching = [value for year, value in pairs if year == item.start.year]
            if len(matching) != 1:
                raise ToolError("value_not_confirmed")
            try:
                given_ratio = Decimal(str(item.value))
            except (InvalidOperation, ValueError):
                raise ToolError("value_not_confirmed") from None
            if given_ratio != matching[0]:
                raise ToolError("value_mismatch")
        elif item.key in _DATE_KEYS:
            confirmed_dates = _dates_for_field(item.key, item.quote)
            if len(confirmed_dates) != 1:
                raise ToolError("value_not_confirmed")
            if str(item.value) not in confirmed_dates:
                raise ToolError("value_mismatch")

        years = {
            int(match.group(1)) for match in _YEAR_RE.finditer(_strip_dates(item.quote))
        }
        if item.key in _DATE_KEYS:
            # 日期值里的年份不是期间：期间只看上下文（M2 在 #92 复审 P1）
            if context_year is None:
                raise ToolError("period_not_confirmed")
            if not _is_full_year(item.start, item.end, context_year):
                raise ToolError("period_mismatch")
        elif reference is not None and reference.period is not None:
            if (
                item.start != reference.period.start_date
                or item.end != reference.period.end_date
            ):
                raise ToolError("period_mismatch")
        elif item.key in _CNY_KEYS:
            raise ToolError("period_not_confirmed")
        elif years:
            if (
                item.start.year != item.end.year
                or (item.start.month, item.start.day) != (1, 1)
                or (item.end.month, item.end.day) != (12, 31)
                or item.start.year not in years
            ):
                raise ToolError("period_mismatch")
        else:
            # 引文没写年份：只能靠上下文；上下文也没有年份就拒绝猜期间
            if context_year is None:
                raise ToolError("period_not_confirmed")
            if not _is_full_year(item.start, item.end, context_year):
                raise ToolError("period_mismatch")


def _draft(arguments: dict) -> dict:
    items = arguments.get("items")
    source = arguments.get("source")
    if not isinstance(items, list) or not isinstance(source, str):
        raise ToolError("invalid_arguments")
    try:
        candidates = _validated({"items": items}, source)
    except ModelExtractionError:
        raise ToolError("invalid_items") from None
    _check_against_source(candidates, source)
    return {
        "count": len(candidates),
        "items": [
            {
                "key": item.key,
                "value": item.value,
                "unit": item.unit,
                "start": item.start.isoformat(),
                "end": item.end.isoformat(),
                "quote": item.quote,
            }
            for item in candidates
        ],
    }


def _call_tool(name: str, arguments: dict) -> dict:
    if name != _DRAFT_TOOL["name"]:
        raise KeyError(name)
    return _draft(arguments)


def _result_text(payload: dict, *, is_error: bool = False) -> dict:
    return {
        "content": [
            {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
        ],
        "isError": is_error,
    }


def handle(message: dict) -> dict | None:
    """处理一条 JSON-RPC 消息；通知（无 id）返回 ``None``。"""

    method = message.get("method")
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": message.get("id"),
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": message.get("id"), "result": {}}
    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": message.get("id"),
            "result": {"tools": TOOLS},
        }
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            payload = _call_tool(str(name), arguments)
        except KeyError:
            return {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "error": {"code": -32602, "message": "unknown tool"},
            }
        except ToolError as error:
            return {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "result": _result_text({"error": str(error)}, is_error=True),
            }
        return {
            "jsonrpc": "2.0",
            "id": message.get("id"),
            "result": _result_text(payload),
        }
    if "id" not in message:
        return None
    return {
        "jsonrpc": "2.0",
        "id": message.get("id"),
        "error": {"code": -32601, "message": "method not found"},
    }


def main() -> int:
    # 协议走 stdout，日志只能去 stderr；统一 UTF-8，避免 Windows 控制台编码截断中文。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            print(
                json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}),
                flush=True,
            )
            continue
        try:
            response = handle(message)
        except Exception as error:  # noqa: BLE001 - 单条消息失败不能拖垮整个 server
            print(f"mcp server error: {type(error).__name__}", file=sys.stderr)
            if "id" not in message:
                continue
            response = {
                "jsonrpc": "2.0",
                "id": message.get("id"),
                "error": {"code": -32603, "message": "internal error"},
            }
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
