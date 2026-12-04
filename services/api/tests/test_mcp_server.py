"""MCP server/host：工具目录、工具调用与校验（stdio 子进程，不联网）。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.mcp import client

ROOT = Path(__file__).resolve().parents[1]


def _item(**overrides) -> dict:
    item = {
        "key": "rdExpense",
        "value": "120000.00",
        "unit": "CNY",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026 年研发费用 12 万元",
    }
    item.update(overrides)
    return item


def test_the_server_handshake_reports_its_identity():
    payload = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "test", "version": "0"},
            },
        }
    )
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    completed = subprocess.run(
        [sys.executable, "-m", "app.mcp.server"],
        input=payload + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        env=env,
        timeout=20,
    )

    assert completed.returncode == 0, completed.stderr
    message = json.loads(completed.stdout.splitlines()[0])
    assert message["result"]["serverInfo"]["name"] == "huice-assistant-tools"
    assert "tools" in message["result"]["capabilities"]


def test_tools_list_exposes_the_draft_tool_with_a_schema():
    tools = client.list_tools()

    [tool] = [item for item in tools if item["name"] == "build_profile_draft"]
    assert "逐字" in tool["description"]
    schema = tool["inputSchema"]
    assert set(schema["required"]) == {"items", "source"}
    assert schema["properties"]["items"]["items"]["required"] == [
        "key",
        "value",
        "unit",
        "period",
        "quote",
    ]


def test_call_tool_validates_and_returns_normalised_items():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026 年研发费用 12 万元", "items": [_item()]},
    )

    assert result["count"] == 1
    [item] = result["items"]
    assert item["value"] == "120000.00"
    assert item["unit"] == "CNY"
    assert item["start"] == "2026-01-01"


def test_a_paraphrased_quote_is_rejected_by_the_tool():
    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026 年研发费用 12 万元", "items": [_item(quote="改写过的引文")]},
        )

    assert caught.value.kind == "tool_error"


def test_a_value_that_contradicts_the_quote_is_rejected():
    """引文正确但金额不对：不能只验引文存在，还要复核换算结果（M2 在 #92 复审 P1）。"""

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026 年研发费用 12 万元", "items": [_item(value="990000.00")]},
        )

    assert caught.value.kind == "tool_error"


def test_a_year_that_contradicts_the_quote_is_rejected():
    item = _item(period={"startDate": "2025-01-01", "endDate": "2025-12-31"})

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026 年研发费用 12 万元", "items": [item]},
        )

    assert caught.value.kind == "tool_error"


def _person_item(**overrides) -> dict:
    item = {
        "key": "employeeCountEnd",
        "value": "30",
        "unit": "person",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026年员工人数30人",
    }
    item.update(overrides)
    return item


def test_a_non_money_value_that_contradicts_the_quote_is_rejected():
    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026年员工人数30人", "items": [_person_item(value="300")]},
        )

    assert caught.value.kind == "tool_error"


def test_a_person_value_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年员工人数30人", "items": [_person_item()]},
    )

    [item] = result["items"]
    assert item["key"] == "employeeCountEnd"
    assert item["value"] == "30"


def test_a_partial_year_period_is_rejected():
    """年度事实不能保存成同年 6 月的区间（M2 在 #92 复审 P2）。"""

    item = _item(period={"startDate": "2026-06-01", "endDate": "2026-06-30"})

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026 年研发费用 12 万元", "items": [item]},
        )

    assert caught.value.kind == "tool_error"


def _activity_item(**overrides) -> dict:
    item = {
        "key": "rdActivity",
        "value": False,
        "unit": "boolean",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026年公司没有开展研发活动",
    }
    item.update(overrides)
    return item


def _ratio_item(**overrides) -> dict:
    item = {
        "key": "rdExpenseRevenueRatio",
        "value": "0.08",
        "unit": "ratio",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026年研发费用占营业收入比例8%",
    }
    item.update(overrides)
    return item


def test_a_ratio_that_contradicts_the_quote_is_rejected():
    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {
                "source": "2026年研发费用占营业收入比例8%",
                "items": [_ratio_item(value="0.5")],
            },
        )

    assert caught.value.kind == "tool_error"


def test_a_ratio_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年研发费用占营业收入比例8%", "items": [_ratio_item()]},
    )

    [item] = result["items"]
    assert item["value"] == "0.08"


def test_a_boolean_that_contradicts_the_quote_is_rejected():
    """原文说「没有开展研发」，模型给 true：必须拒绝（M2 在 #92 复审 P1）。"""

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026年公司没有开展研发活动", "items": [_activity_item(value=True)]},
        )

    assert caught.value.kind == "tool_error"


def test_a_boolean_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年公司没有开展研发活动", "items": [_activity_item()]},
    )

    [item] = result["items"]
    assert item["key"] == "rdActivity"
    assert item["value"] is False


def test_a_period_is_rejected_when_the_source_has_no_year_at_all():
    """来源只有「员工人数30人」：期间无从确认，不能替用户猜 2026（M2 在 #92 复审 P1）。"""

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "员工人数30人", "items": [_person_item(quote="员工人数30人")]},
        )

    assert caught.value.kind == "tool_error"


def test_a_period_from_the_surrounding_context_is_accepted():
    source = "2026年。员工人数30人"
    result = client.call_tool(
        "build_profile_draft",
        {"source": source, "items": [_person_item(quote="员工人数30人")]},
    )

    [item] = result["items"]
    assert item["start"] == "2026-01-01"


def _date_item(**overrides) -> dict:
    item = {
        "key": "establishedDate",
        "value": "2020-01-01",
        "unit": "date",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026年公司成立日期为2020-01-01",
    }
    item.update(overrides)
    return item


def test_a_date_that_contradicts_the_quote_is_rejected():
    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {
                "source": "2026年公司成立日期为2020-01-01",
                "items": [_date_item(value="2010-01-01")],
            },
        )

    assert caught.value.kind == "tool_error"


def test_a_date_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年公司成立日期为2020-01-01", "items": [_date_item()]},
    )

    [item] = result["items"]
    assert item["value"] == "2020-01-01"


def test_a_year_only_quote_cannot_confirm_a_date():
    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": "2026年公司成立于2020年", "items": [_date_item(quote="2026年公司成立于2020年")]},
        )

    assert caught.value.kind == "tool_error"


def test_an_unknown_tool_is_rejected():
    with pytest.raises(client.McpError):
        client.call_tool("drop_everything", {})
