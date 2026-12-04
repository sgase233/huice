"""画像字段与单位的中文名——**后端唯一一份**。

为什么要放在后端：惠说惠做的追问文案（「这笔研发费用属于哪个年度？」）、草稿卡摘要
（「2026 年 · 研发费用、营业收入」）都由后端拼；如果前端另有一份字典，两边会慢慢漂开。
M2 在 #88 复审时确认「字段中文名由后端给」，前端不再自建映射。

字段顺序与 `schemas.FactKey` 一致；新增字段时两边要同时改（测试里有一条守卫比对集合）。
"""

from __future__ import annotations

#: 18 个画像字段的中文名。
FACT_LABELS: dict[str, str] = {
    "region": "注册地区",
    "industry": "行业",
    "establishedDate": "成立日期",
    "taxableIncome": "应纳税所得额",
    "rdExpense": "研发费用",
    "rdActivity": "研发活动",
    "employeeCountStart": "期初职工人数",
    "employeeCountEnd": "期末职工人数",
    "assetsStart": "期初资产总额",
    "assetsEnd": "期末资产总额",
    "revenue": "营业收入",
    "equityFinancing": "股权融资额",
    "rdExpenseIncrease": "研发费用增长率",
    "rdExpenseRevenueRatio": "研发费用占营业收入比例",
    "rdAddDeductionClaimed": "是否申报研发费用加计扣除",
    "creditRecord": "信用记录",
    "specificMarketSince": "细分市场起始日期",
    "independentLegalEntity": "是否独立法人",
}

#: 6 类单位的中文名（与 `schemas.FactUnit` 一致）。
UNIT_LABELS: dict[str, str] = {
    "code": "",
    "date": "",
    "CNY": "人民币",
    "boolean": "",
    "person": "人",
    "ratio": "比例",
}


def label_of(key: str) -> str:
    """字段中文名；未知键回退成键本身（不抛错，避免因为新增字段让整轮整理失败）。"""

    return FACT_LABELS.get(key, key)


def unit_label_of(unit: str) -> str:
    return UNIT_LABELS.get(unit, unit)
