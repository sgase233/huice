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

from ..assistant.model import ModelExtractionError, _validated
from ..domain.rules import FACT_UNITS

#: 金额类字段：值和年度必须能从来源原句里复核出来（M2 在 #92 复审 P1）。
_CNY_KEYS = frozenset(key for key, unit in FACT_UNITS.items() if unit == "CNY")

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

    - 金额类字段：必须找到同字段、同句的规则候选，且值、期间年份完全一致；
      找不到（原文里没有可换算的金额）也拒绝——无法确认就不放行；
    - 其它字段：引文里明确写了年份时，期间年份必须与引文一致（年份来自上下文的仍允许）。
    """

    from ..assistant.service import ConversationMessage, analyse

    expected = analyse([ConversationMessage(id="__mcp_source__", text=source)]).candidates
    for item in candidates:
        related = [
            candidate
            for candidate in expected
            if candidate.key == item.key
            and (candidate.quote in item.quote or item.quote in candidate.quote)
        ]
        if item.key in _CNY_KEYS:
            if not related:
                raise ToolError("value_not_confirmed")
            # 同一句里后者为准，与去重口径一致
            reference = related[-1]
            if str(reference.value) != str(item.value):
                raise ToolError("value_mismatch")
            if reference.period is None:
                raise ToolError("period_not_confirmed")
            if (
                item.start.year != reference.period.start_date.year
                or item.end.year != reference.period.end_date.year
            ):
                raise ToolError("period_mismatch")
            continue

        years = {int(match.group(1)) for match in _YEAR_RE.finditer(item.quote)}
        reference = related[-1] if related else None
        if reference is not None and reference.period is not None:
            # 规则层已经把年度归对了（如行业），期间必须与它一致
            if (
                item.start.year != reference.period.start_date.year
                or item.end.year != reference.period.end_date.year
            ):
                raise ToolError("period_mismatch")
        elif years and not (item.start.year in years and item.end.year in years):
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
        response = handle(message)
        if response is not None:
            print(json.dumps(response, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
