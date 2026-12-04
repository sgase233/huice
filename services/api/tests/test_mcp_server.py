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


def test_a_boolean_is_matched_to_its_own_year():
    source = "2024年开展研发活动，2026年没有开展研发活动"

    wrong_year = _activity_item(
        quote=source,
        value=False,
        period={"startDate": "2024-01-01", "endDate": "2024-12-31"},
    )
    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [wrong_year]})

    right_year = _activity_item(quote=source, value=False)
    result = client.call_tool(
        "build_profile_draft", {"source": source, "items": [right_year]}
    )
    [returned] = result["items"]
    assert returned["value"] is False
    assert returned["start"] == "2026-01-01"


def test_a_boolean_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年公司没有开展研发活动", "items": [_activity_item()]},
    )

    [item] = result["items"]
    assert item["key"] == "rdActivity"
    assert item["value"] is False


def _region_item(**overrides) -> dict:
    item = {
        "key": "region",
        "value": "440300",
        "unit": "code",
        "period": {"startDate": "2026-01-01", "endDate": "2026-12-31"},
        "quote": "2026年注册地区为440300",
    }
    item.update(overrides)
    return item


def test_a_growth_rate_is_not_mistaken_for_a_ratio():
    source = "2026年研发费用增长10%"
    item = _ratio_item(value="0.1", quote=source)

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_a_region_code_must_appear_in_the_quote():
    source = "2026年注册地区为深圳市"
    item = _region_item(quote=source)

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_a_region_code_matching_the_quote_is_accepted():
    result = client.call_tool(
        "build_profile_draft",
        {"source": "2026年注册地区为440300", "items": [_region_item()]},
    )

    [item] = result["items"]
    assert item["value"] == "440300"


def test_a_repeated_quote_with_different_years_is_ambiguous():
    """同一引文出现两次、年份不同：期间归属有歧义，拒绝（M2 在 #92 复审 P2）。"""

    source = "2024年。员工人数30人。2026年。员工人数30人"
    item = _person_item(
        quote="员工人数30人",
        period={"startDate": "2024-01-01", "endDate": "2024-12-31"},
    )

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_a_repeated_quote_with_the_same_year_is_accepted():
    source = "2024年。员工人数30人。2024年。员工人数30人"
    item = _person_item(
        quote="员工人数30人",
        period={"startDate": "2024-01-01", "endDate": "2024-12-31"},
    )

    result = client.call_tool(
        "build_profile_draft", {"source": source, "items": [item]}
    )

    assert result["count"] == 1


def test_a_person_value_must_come_from_the_quote():
    """引文指向研发活动那句时，不能拿另一句的员工人数（M2 在 #92 复审 P2）。"""

    source = "2026年员工人数30人。2026年公司开展研发活动"
    item = _person_item(quote="2026年公司开展研发活动")

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_a_boolean_value_must_come_from_the_quote():
    source = "2026年公司开展研发活动。2026年员工人数30人"
    item = _activity_item(quote="2026年员工人数30人", value=True)

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_a_ratio_value_must_come_from_the_quote():
    source = "2026年研发费用占营业收入比例8%。2026年公司开展研发活动"
    item = _ratio_item(quote="2026年公司开展研发活动")

    with pytest.raises(client.McpError):
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})


def test_multiple_facts_are_validated_together():
    """多条事实一起校验时不能互相覆盖中间状态（M2 在 #92 复审 P1）。"""

    source = "2026年员工人数30人，开展研发活动"
    items = [
        _person_item(quote=source),
        _activity_item(quote=source, value=True),
    ]

    result = client.call_tool(
        "build_profile_draft", {"source": source, "items": items}
    )

    assert result["count"] == 2
    assert {item["key"] for item in result["items"]} == {
        "employeeCountEnd",
        "rdActivity",
    }


def test_a_person_count_is_matched_to_its_own_year():
    """同一段话两个年度：2026 年的人数不能用 2020 年的 30 人。"""

    source = "2020年员工人数30人，2026年员工人数50人"
    item = _person_item(value="30", quote=source)

    with pytest.raises(client.McpError) as caught:
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})

    assert caught.value.kind == "tool_error"


def test_a_research_staff_count_is_not_mistaken_for_the_total():
    source = "2026年员工人数30人，其中研发人员10人"
    item = _person_item(value="30", quote=source)

    result = client.call_tool("build_profile_draft", {"source": source, "items": [item]})

    [returned] = result["items"]
    assert returned["value"] == "30"


def test_a_ratio_is_matched_to_its_own_year():
    source = "2024年研发费用占营业收入比例5%，2026年研发费用占营业收入比例8%"
    item = _ratio_item(value="0.05", quote=source)

    with pytest.raises(client.McpError) as caught:
        client.call_tool("build_profile_draft", {"source": source, "items": [item]})

    assert caught.value.kind == "tool_error"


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


def test_a_date_is_not_assigned_to_the_wrong_field():
    """同一句有两个日期：成立日期不能拿细分市场的日期（M2 在 #92 复审 P1）。"""

    quote = "2026年公司成立于2020-01-01，开始经营细分市场于2022-03-01"

    with pytest.raises(client.McpError) as caught:
        client.call_tool(
            "build_profile_draft",
            {"source": quote, "items": [_date_item(quote=quote, value="2022-03-01")]},
        )

    assert caught.value.kind == "tool_error"


def test_the_other_date_field_still_accepts_its_own_date():
    quote = "2026年公司成立于2020-01-01，开始经营细分市场于2022-03-01"
    item = _date_item(
        key="specificMarketSince", quote=quote, value="2022-03-01"
    )

    result = client.call_tool(
        "build_profile_draft", {"source": quote, "items": [item]}
    )

    [returned] = result["items"]
    assert returned["key"] == "specificMarketSince"
    assert returned["value"] == "2022-03-01"


def test_a_chinese_date_value_does_not_become_the_period():
    """「2020年1月1日」里的 2020 是值，不是期间；期间应取上下文 2026。"""

    source = "2026年。公司成立于2020年1月1日"
    item = _date_item(quote="公司成立于2020年1月1日", value="2020-01-01")

    result = client.call_tool(
        "build_profile_draft", {"source": source, "items": [item]}
    )

    [returned] = result["items"]
    assert returned["value"] == "2020-01-01"
    assert returned["start"] == "2026-01-01"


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
