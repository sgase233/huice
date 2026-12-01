"""行业代码表（``app/domain/industry_codes.py``）的结构守卫。

表是**数据**，所以这里断言的是形状与总量：20 个门类、97 个大类、代码唯一、组合写法与
大类一一对应。内容口径来自 GB/T 4754-2017；若将来补修改单，先改这里的计数与版本串。
"""

from __future__ import annotations

import re

from app.domain import industry_codes as table


def test_the_table_has_20_categories_and_97_majors():
    assert len(table.CATEGORIES) == 20
    assert len(table.MAJORS) == 97


def test_category_codes_run_a_to_t_and_major_codes_are_unique():
    assert sorted(table.CATEGORIES) == list("ABCDEFGHIJKLMNOPQRST")

    major_codes = [item.major_code for item in table.MAJORS]
    assert len(set(major_codes)) == len(major_codes)
    assert major_codes == sorted(major_codes)
    # 标准里大类代码从 01 连续排到 97，没有跳号。
    assert major_codes == [f"{number:02d}" for number in range(1, 98)]


def test_every_major_points_at_a_real_category():
    for item in table.MAJORS:
        assert item.category_code in table.CATEGORIES
        assert item.category_name == table.CATEGORIES[item.category_code]
        assert re.fullmatch(r"[A-T]\d{2}", item.composite_code)


def test_normalize_accepts_both_written_forms_and_rejects_unknown_codes():
    assert table.normalize_code("C39") == "C39"
    assert table.normalize_code("c39") == "C39"
    assert table.normalize_code("39") == "C39"
    assert table.normalize_code(" F51 ") == "F51"

    # 表外代码一律拒绝：助手不能自拟，画像也不该收。
    assert table.normalize_code("Z99") is None
    assert table.normalize_code("C99") is None
    assert table.normalize_code("39C") is None
    assert table.normalize_code("") is None


def test_describe_returns_names_for_a_composite_code():
    described = table.describe("C39")

    assert described is not None
    assert described["code"] == "C39"
    assert described["majorName"] == "计算机、通信和其他电子设备制造业"
    assert described["categoryName"] == "制造业"
    assert described["standardVersion"] == table.STANDARD_VERSION
    assert table.describe("Z99") is None


def test_search_matches_names_and_falls_back_to_character_overlap():
    assert any(item.major_code == "65" for item in table.search("软件"))
    assert any(item.major_code == "39" for item in table.search("计算机"))

    # 只有描述、没有标准名称时给候选，不猜也不报错。
    candidates = table.search("做机械设备的")
    assert candidates
    assert all(item.major_code in {item_in_table.major_code for item_in_table in table.MAJORS} for item in candidates)


def test_allowed_codes_cover_both_forms_and_nothing_else():
    assert "C39" in table.ALLOWED_CODES
    assert "39" in table.ALLOWED_CODES
    assert "Z99" not in table.ALLOWED_CODES


def test_table_digest_reports_version_and_counts():
    digest = table.table_digest()

    assert digest["standardVersion"] == "GB/T 4754-2017"
    assert digest["categoryCount"] == 20
    assert digest["majorCount"] == 97
