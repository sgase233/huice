"""惠说惠做整理规则：三态、金额与期间、引文与行业。

对齐 #89 演示的文案——前端把固定样例换成接口后，界面要逐字一致。
"""

from __future__ import annotations

from app.assistant.service import ConversationMessage, analyse, build_reply, wants_summary


def _user(mid: str, text: str) -> ConversationMessage:
    return ConversationMessage(id=mid, text=text)


def test_amount_without_period_asks_for_the_year():
    reply = build_reply(
        text="研发费用 12 万元",
        messages=[_user("c1", "研发费用 12 万元")],
        current_values={},
    )

    assert reply.kind == "clarification"
    assert "研发费用" in reply.text and "年度" in reply.text
    assert reply.questions == ["研发费用属于哪个年度？"]
    assert reply.items == []


def test_complete_amounts_without_mention_just_acknowledge():
    text = "2026 年研发费用 12 万元，营业收入 300 万元"
    reply = build_reply(text=text, messages=[_user("c1", text)], current_values={})

    assert reply.kind == "reply"
    assert "已记录" in reply.text
    assert "@惠说惠做" in reply.text
    assert reply.items == []


def test_mention_produces_a_draft_with_labels_and_quotes():
    text = "2026 年研发费用 12 万元，营业收入 300 万元"
    reply = build_reply(
        text="@惠说惠做",
        messages=[_user("c1", text)],
        current_values={("rdExpense", "2026-01-01"): "100000"},
    )

    assert reply.kind == "profile_draft"
    keys = {item.key: item for item in reply.items}
    assert keys["rdExpense"].value == "120000.00"
    assert keys["revenue"].value == "3000000.00"
    assert keys["rdExpense"].label == "研发费用"
    assert keys["rdExpense"].unit_label == "人民币"
    assert keys["rdExpense"].current_value == "100000"
    # 引文逐字来自用户原话
    for item in reply.items:
        assert item.evidence[0].quote in text
        assert item.evidence[0].message_id == "c1"


def test_a_later_year_fills_the_earlier_amount():
    messages = [_user("c1", "研发费用 12 万元"), _user("c2", "2026 年")]
    reply = build_reply(text="@惠说惠做", messages=messages, current_values={})

    assert reply.kind == "profile_draft"
    assert reply.items[0].period.start_date.isoformat() == "2026-01-01"


def test_mention_with_nothing_to_summarise_guides_instead_of_drafting():
    reply = build_reply(text="@惠说惠做", messages=[], current_values={})

    assert reply.kind == "reply"
    assert "请先说说企业情况" in reply.text


def test_mention_with_amount_but_no_year_still_asks():
    reply = build_reply(
        text="@惠说惠做", messages=[_user("c1", "研发费用 12 万元")], current_values={}
    )

    assert reply.kind == "clarification"
    assert "年度" in reply.text


def test_industry_is_only_suggested_on_a_unique_dictionary_match():
    text = "我们从事软件和信息技术服务业，2026 年研发费用 120 万元"
    analysis = analyse([_user("c1", text)])

    industries = [item for item in analysis.candidates if item.key == "industry"]
    assert len(industries) == 1
    assert industries[0].value.startswith("I")

    vague = analyse([_user("c1", "我们做点杂七杂八的，2026 年研发费用 120 万元")])
    assert not [item for item in vague.candidates if item.key == "industry"]


def test_money_units_and_rounding():
    analysis = analyse([_user("c1", "2026 年研发费用 1.5 亿元，营业收入 300 万元")])
    values = {item.key: item.value for item in analysis.candidates}

    assert values["rdExpense"] == "150000000.00"
    assert values["revenue"] == "3000000.00"


def test_wants_summary_only_when_the_message_starts_with_the_mention():
    assert wants_summary("@惠说惠做")
    assert wants_summary("  @惠说惠做 帮我整理")
    assert not wants_summary("请帮我@惠说惠做")


def test_items_from_a_file_point_at_the_file_and_page():
    from app.assistant.service import FilePage

    page = FilePage(
        file_id="11111111-1111-4111-8111-111111111111",
        name="财报.pdf",
        page=3,
        text="2026 年研发费用 120 万元。",
    )
    reply = build_reply(text="@惠说惠做", messages=[], current_values={}, file_pages=[page])

    assert reply.kind == "profile_draft"
    [item] = reply.items
    evidence = item.evidence[0]
    assert str(evidence.file_id) == "11111111-1111-4111-8111-111111111111"
    assert evidence.page == 3
    assert evidence.quote in page.text
    assert evidence.message_id is None


def test_a_page_without_text_contributes_nothing():
    from app.assistant.service import FilePage

    blank = FilePage(file_id="f", name="扫描件.pdf", page=1, text="   ", ocr=True)
    reply = build_reply(text="@惠说惠做", messages=[], current_values={}, file_pages=[blank])

    assert reply.kind == "reply"
    assert reply.items == []

def test_negative_amounts_are_preserved():
    reply = build_reply(
        text="@惠说惠做",
        messages=[_user("c1", "2026年应纳税所得额为-12万元")],
        current_values={},
    )

    assert reply.kind == "profile_draft"
    assert reply.items[0].value == "-120000.00"


def test_an_amount_is_not_mistaken_for_a_year():
    """「研发费用 2024 元」里的 2024 是金额，不是年度，应当先追问年度。"""

    reply = build_reply(
        text="研发费用 2024 元",
        messages=[_user("c1", "研发费用 2024 元")],
        current_values={},
    )

    assert reply.kind == "clarification"
    assert "年度" in reply.text

def test_the_same_fact_from_chat_and_file_appears_once_pointing_at_the_file():
    from app.assistant.service import FilePage

    from uuid import uuid4

    sentence = "2026 年研发费用 120 万元"
    file_id = str(uuid4())
    page = FilePage(file_id=file_id, name="研发.txt", page=2, text=sentence)
    reply = build_reply(
        text="@惠说惠做",
        messages=[_user("c1", sentence)],
        current_values={},
        file_pages=[page],
    )

    [item] = reply.items
    assert str(item.evidence[0].file_id) == file_id
    assert item.evidence[0].page == 2

def test_a_later_correction_wins_over_the_earlier_value():
    """用户明确更正后，草稿用最新值，引文指向更正那条消息。"""

    messages = [
        _user("c1", "2026 年研发费用 12 万元"),
        _user("c2", "更正，2026 年研发费用 15 万元"),
    ]
    reply = build_reply(text="@惠说惠做", messages=messages, current_values={})

    [item] = reply.items
    assert item.value == "150000.00"
    assert item.evidence[0].message_id == "c2"


def test_attachment_text_counts_towards_the_model_budget():
    from app.assistant.service import FilePage, _within_budget

    page = FilePage(
        file_id="f",
        name="长材料.txt",
        page=1,
        text="研" * 20_000,
    )
    messages, pages, truncated = _within_budget([_user("c1", "短消息")], [page])

    total = sum(len(item.text) for item in messages) + sum(len(p.text) for p in pages)
    assert total <= 12_000
    assert truncated is True

def test_a_correction_after_an_upload_wins_over_the_material():
    """先传材料（12 万）、后口头更正（15 万）：以更正为准，引文指向更正消息。"""

    from app.assistant.service import FilePage

    page = FilePage(
        file_id="11111111-1111-4111-8111-111111111111",
        name="研发.txt",
        page=1,
        text="2026 年研发费用 12 万元",
        order=0,
    )
    correction = ConversationMessage(id="c2", text="更正，2026 年研发费用 15 万元", order=1)
    reply = build_reply(
        text="@惠说惠做",
        messages=[correction],
        current_values={},
        file_pages=[page],
    )

    [item] = reply.items
    assert item.value == "150000.00"
    assert item.evidence[0].message_id == "c2"


def test_a_single_oversized_page_is_truncated_not_dropped():
    from app.assistant.service import FilePage, _within_budget

    page = FilePage(
        file_id="f",
        name="超长材料.txt",
        page=1,
        text="2026 年研发费用 120 万元。" + "研" * 20_000,
    )
    messages, pages, truncated = _within_budget(
        [_user("c1", "请整理这份材料")], [page]
    )

    assert truncated is True
    assert messages, "最近一条消息必须保留"
    assert pages, "材料应当保留截断片段，而不是整页丢弃"
    total = sum(len(item.text) for item in messages) + sum(len(p.text) for p in pages)
    assert total <= 12_000

def test_a_year_from_an_old_attachment_does_not_override_a_later_message():
    """附件里的 2024 年不能覆盖用户随后补充的 2026 年。"""

    from app.assistant.service import FilePage

    page = FilePage(
        file_id="11111111-1111-4111-8111-111111111111",
        name="旧材料.txt",
        page=1,
        text="2024 年营业收入 20 万元",
        order=0,
    )
    messages = [
        ConversationMessage(id="c1", text="2026 年", order=1),
        ConversationMessage(id="c2", text="研发费用 12 万元", order=2),
    ]
    reply = build_reply(
        text="@惠说惠做",
        messages=messages,
        current_values={},
        file_pages=[page],
    )

    items = {item.key: item for item in reply.items}
    assert items["rdExpense"].period.start_date.isoformat() == "2026-01-01"
    assert items["revenue"].period.start_date.isoformat() == "2024-01-01"

def test_years_inside_one_message_follow_sentence_order():
    """同一条消息里「2024 年…。2026 年。研发费用 12 万」：研发费用应归 2026。"""

    text = "2024年营业收入20万元。2026年。研发费用12万元"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    items = {item.key: item for item in reply.items}
    assert items["rdExpense"].period.start_date.isoformat() == "2026-01-01"
    assert items["revenue"].period.start_date.isoformat() == "2024-01-01"

def test_years_in_different_pdf_pages_keep_page_order():
    """第 1 页 2024 年、第 2 页 2026 年：各自句子里的年份不能被对方的页打乱。"""

    from app.assistant.service import FilePage

    pages = [
        FilePage(file_id="11111111-1111-4111-8111-111111111111", name="材料.pdf", page=1,
                 text="2024年。研发费用12万元", order=0),
        FilePage(file_id="11111111-1111-4111-8111-111111111111", name="材料.pdf", page=2,
                 text="2026年。营业收入20万元", order=0),
    ]
    reply = build_reply(text="@惠说惠做", messages=[], current_values={}, file_pages=pages)

    items = {item.key: item for item in reply.items}
    assert items["rdExpense"].period.start_date.isoformat() == "2024-01-01"
    assert items["revenue"].period.start_date.isoformat() == "2026-01-01"


def test_industry_gets_a_year_from_the_next_sentence_or_message():
    """「我们从事软件开发。2026年」：行业也要归到 2026，而不是缺年度。"""

    text = "我们从事软件开发。2026年"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    items = {item.key: item for item in reply.items}
    assert "industry" in items
    assert items["industry"].period.start_date.isoformat() == "2026-01-01"

    reverse = build_reply(
        text="@惠说惠做",
        messages=[_user("c1", "2026年。我们从事软件开发")],
        current_values={},
    )
    reversed_items = {item.key: item for item in reverse.items}
    assert reversed_items["industry"].period.start_date.isoformat() == "2026-01-01"

def test_a_correction_inside_the_same_message_wins():
    """同一句话里先说 12 万、再说「更正，15 万」：以更正为准。"""

    text = "2026年研发费用12万元。更正，2026年研发费用15万元"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    [item] = reply.items
    assert item.value == "150000.00"
    assert "更正" in item.evidence[0].quote


def test_each_amount_takes_the_year_next_to_it():
    """一句话里两个年份：2024 归营业收入、2026 归研发费用。"""

    text = "2024年营业收入20万元，2026年研发费用12万元"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    items = {item.key: item for item in reply.items}
    assert items["revenue"].period.start_date.isoformat() == "2024-01-01"
    assert items["rdExpense"].period.start_date.isoformat() == "2026-01-01"

def test_a_correction_within_one_sentence_wins_by_position():
    """同一句话里「12 万元，更正为 15 万元」：按句内位置取后者。"""

    text = "2026年研发费用12万元，更正为15万元"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    [item] = reply.items
    assert item.value == "150000.00"


def test_a_year_after_the_amount_is_linked_when_explicit():
    """「研发费用12万元是2026年的」：落在金额后面的年份也要用上。"""

    text = "2024年营业收入20万元，研发费用12万元是2026年的"
    reply = build_reply(text="@惠说惠做", messages=[_user("c1", text)], current_values={})

    items = {item.key: item for item in reply.items}
    assert items["revenue"].period.start_date.isoformat() == "2024-01-01"
    assert items["rdExpense"].period.start_date.isoformat() == "2026-01-01"
