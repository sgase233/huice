"""把一段会话整理成「追问 / 回执 / 草稿」。

# 规则优先

第一阶段不依赖模型：金额、期间、字段名都能用句式可靠地定位，先出结果；模型进来之后
只替换「从自由文本里挑字段」这一层，三态与引用结构不变（Phase 5 的验收就是拿同一批
样例比较 fixture 与 deepseek 的 `kind` 与 `items` 结构一致）。

# 引文逐字

每条建议值的 `quote` 都是用户原话里**逐字出现**的句子，`messageId` 指向那条消息；
保存草稿时前端不再回传引文，服务端也不需要——它只是让人能点开核对。

# 三态怎么选

- 有金额但缺期间 → ``clarification``（先问年度，不猜）；
- 有完整信息、但用户还没发 ``@惠说惠做`` → ``reply``（回执，不出草稿）；
- ``@惠说惠做`` 且信息完整 → ``profile_draft``；
- 会话里什么都没读到 → ``reply``（引导），不发空草稿。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from ..domain.fact_labels import FACT_LABELS, label_of, unit_label_of
from ..domain.industry_codes import search as search_industry
from ..schemas import AssistantEvidence, AssistantItem, AssistantReply, AssistantUsage, Period

#: 送给模型的上下文预算：最近 20 条消息、合计不超过 12,000 字（M2 在 #88 确认的口径）。
CONTEXT_MESSAGE_LIMIT = 20
CONTEXT_CHAR_LIMIT = 12_000

#: 触发整理：消息以 @ 提及时（去掉首尾空白后）。
SUMMARIZE_MENTION = "@惠说惠做"

#: 「12 万元」「3 亿元」这类金额；单位只收这三种，其余交给追问。
_AMOUNT = re.compile(r"(?P<num>-?\d+(?:\.\d+)?)\s*(?P<unit>亿元|万元|元)")
_YEAR = re.compile(r"(?P<year>20\d{2})\s*年")
#: 金额后面「是/属于/为 YYYY 年」的明确关联（「12 万元是 2026 年的」）。
_YEAR_LINK = re.compile(r"^\s*(?:是|属于|为)\s*(?P<year>20\d{2})\s*年")
_SENTENCE_SPLIT = re.compile("[。；;\n]")

#: 字段关键词 → FactKey。顺序有意义：「研发费用占营业收入比例」要先于「研发费用」。
_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("rdExpenseRevenueRatio", ("研发费用占营业收入", "研发费用占比", "研发投入占比")),
    ("rdExpenseIncrease", ("研发费用增长", "研发投入增长")),
    ("rdExpense", ("研发费用", "研发投入")),
    ("revenue", ("营业收入", "销售收入", "营收")),
    ("taxableIncome", ("应纳税所得额",)),
    ("equityFinancing", ("股权融资", "融资额")),
    ("employeeCountEnd", ("员工人数", "职工人数", "从业人数", "期末员工")),
    ("assetsEnd", ("资产总额", "总资产")),
)

#: 单位换算：统一成「元」，保留两位小数（与画像里的十进制字符串一致）。
_UNIT_FACTOR = {"元": Decimal(1), "万元": Decimal(10_000), "亿元": Decimal(100_000_000)}

#: 行业描述的分句：只在这类句式里找行业，避免把「研发费用」里的词误判成行业。
_INDUSTRY_HINT = re.compile(r"(?:我们|本企业|公司)?(?:是|做|从事|属于).{0,20}")


@dataclass(frozen=True, slots=True)
class Candidate:
    """从用户原话或上传文件里读到的一条候选事实。

    ``message_id`` 与 ``file_id/page`` 二选一：对话来的指向消息，文件来的指向「哪个文件第几页」。
    """

    key: str
    value: str
    quote: str
    message_id: str | None = None
    file_id: str | None = None
    page: int | None = None
    year: int | None = None
    start_date: date | None = None
    end_date: date | None = None
    #: 模型给的单位；规则层为 None（按字段默认值推断）。
    unit: str | None = None
    #: 在会话里出现的顺序（轮次）。
    order: int = 0
    #: 在「句子流」里的位置：同一条消息内的两句话靠它比较先后，
    #: 否则同消息里的更正会被当成并列而保留旧值（M2 在 #92 复审 P1）。
    seq: int = 0
    #: 在句内的字符位置：同一句话里「12 万元，更正为 15 万元」也要按先后取后者。
    pos: int = 0

    @property
    def period(self) -> Period | None:
        if self.start_date is not None and self.end_date is not None:
            return Period(start_date=self.start_date, end_date=self.end_date)
        if self.year is None:
            return None
        return Period(start_date=date(self.year, 1, 1), end_date=date(self.year, 12, 31))


@dataclass(frozen=True, slots=True)
class FilePage:
    """上传文件的一页文本；``ocr`` 表示这一页是识别出来的（可信度与文本层不同）。

    ``order`` 是「这份附件第一次出现的消息序号」：附件候选必须排在所属消息的位置，
    否则「先传材料、后口头更正」会被材料覆盖（M2 在 #92 复审 P1-1）。
    """

    file_id: str
    name: str
    page: int
    text: str
    ocr: bool = False
    order: int = 0


@dataclass(slots=True)
class ConversationMessage:
    """一轮对话消息。整理只扫描用户侧；普通对话需要带上助手回答（``role``）。

    ``order`` 是这条消息在**全部用户轮次**里的位置（含只有附件、没有文字的那一轮）：
    附件顺序也按它来排，才能做到「先传材料、后口头更正」时以更正为准。
    """

    id: str
    text: str
    order: int | None = None
    role: str = "user"


@dataclass(slots=True)
class Analysis:
    candidates: list[Candidate] = field(default_factory=list)
    #: 模型调用用量（规则层为空）；路由据此写 model_usage。
    usage: object | None = None
    missing_period: Candidate | None = None
    year: int | None = None

    @property
    def complete(self) -> list[Candidate]:
        return [item for item in self.candidates if item.period is not None]


def wants_summary(text: str) -> bool:
    return text.strip().startswith(SUMMARIZE_MENTION)


def _money(raw: str, unit: str) -> str | None:
    try:
        amount = Decimal(raw) * _UNIT_FACTOR[unit]
    except (InvalidOperation, KeyError):
        return None
    return str(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _split(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]


def _industry_candidate(text: str, message_id: str) -> Candidate | None:
    """行业描述 → 代码。只有**唯一命中**才给建议，含糊就交给追问。"""

    if not _INDUSTRY_HINT.search(text):
        return None
    hits = search_industry(text, limit=2)
    if len(hits) != 1:
        return None
    major = hits[0]
    return Candidate(
        key="industry",
        value=major.composite_code,
        quote=text,
        message_id=message_id,
    )


def _key_for(segment: str) -> str | None:
    """在一段文字里找字段关键词；关键词表按「长词优先」排序，先命中先用。"""

    for key, keywords in _KEYWORD_RULES:
        if any(word in segment for word in keywords):
            return key
    return None


def analyse(
    messages: list[ConversationMessage], file_pages: list[FilePage] | None = None
) -> Analysis:
    """从**整个会话**（聊天 + 上传文件的分页文本）里抽候选。

    期间用「最后提到的年份」补齐——用户先说金额、后补年度也能拼成完整的事实。
    每条候选都记住它从哪来：聊天的带 ``message_id``，文件的带 ``file_id + page``。
    """

    analysis = Analysis()

    # 按**实际会话顺序**排：先按消息/附件所在的轮次，再按同轮里的句子/页次序。
    # 只按消息序号比较时，同一条消息里的「2024 年…。2026 年。研发费用 12 万」
    # 会被判成并列，从而取错年份（M2 在 #92 复审 P1）。
    # 排序键：(轮次, 同一轮内先消息后附件, 文件在列表中的出现次序, 页码, 句序)。
    # 少了「文件次序 + 页码」时，多页材料的所有第 1 句会排到一起，
    # 「第 1 页 2024 年… / 第 2 页 2026 年…」就会把研发费用归到 2026（M2 在 #92 复审 P1）。
    stream: list[tuple[tuple[int, int, int, int, int], str, object]] = []
    for index, message in enumerate(messages):
        message_order = message.order if message.order is not None else index
        for seq, sentence in enumerate(_split(message.text)):
            stream.append(((message_order, 0, 0, 0, seq), "message", (sentence, message.id)))
    for file_index, page in enumerate(file_pages or []):
        for seq, sentence in enumerate(_split(page.text)):
            stream.append(
                ((page.order, 1, file_index, page.page, seq), "file", (sentence, page))
            )
    stream.sort(key=lambda item: item[0])

    #: 每个候选在 stream 里的位置 → 缺少年份时向前/向后找最近的年份。
    pending: list[tuple[int, int]] = []
    year_events: list[tuple[int, int]] = []
    current_year: int | None = None

    for position, (sort_key, kind, payload) in enumerate(stream):
        order = sort_key[0]
        if kind == "message":
            sentence, message_id = payload  # type: ignore[misc]
            file_id = page_no = None
        else:
            sentence, page_obj = payload  # type: ignore[misc]
            message_id = None
            file_id, page_no = page_obj.file_id, page_obj.page

        # 一年可能出现多次（「2024 年营业收入…，2026 年研发费用…」），
        # 每个金额取它前面最近的那个年份；前面没有就取后面最近的那个。
        years_in_sentence = [
            (match.start(), int(match.group("year"))) for match in _YEAR.finditer(sentence)
        ]
        sentence_year = years_in_sentence[-1][1] if years_in_sentence else None
        if sentence_year is not None:
            current_year = sentence_year
            for _, value_year in years_in_sentence:
                year_events.append((position, value_year))
            analysis.year = sentence_year

        def year_for_amount(match_start: int, match_end: int) -> int | None:
            """金额的年度：先看后面有没有「是/属于/为 YYYY 年」的明确关联，
            再看前面最近的年份，最后看后面最近的年份。"""

            suffix = sentence[match_end : match_end + 12]
            linked = _YEAR_LINK.search(suffix)
            if linked is not None:
                return int(linked.group("year"))
            before = [item for item in years_in_sentence if item[0] <= match_start]
            if before:
                return max(before)[1]
            after = [item for item in years_in_sentence if item[0] > match_start]
            return min(after)[1] if after else None

        for amount_match in _AMOUNT.finditer(sentence):
            value = _money(amount_match.group("num"), amount_match.group("unit"))
            if value is None:
                continue
            prefix = sentence[: amount_match.start()][-12:]
            key = _key_for(prefix) or _key_for(sentence)
            if key is None:
                continue
            own_year = year_for_amount(amount_match.start(), amount_match.end())
            analysis.candidates.append(
                Candidate(
                    key=key,
                    value=value,
                    quote=sentence,
                    message_id=message_id,
                    file_id=file_id,
                    page=page_no,
                    year=own_year or current_year,
                    order=order,
                    seq=position,
                    pos=amount_match.start(),
                )
            )
            if own_year is None and current_year is None:
                pending.append((len(analysis.candidates) - 1, position))

        industry = _industry_candidate(sentence, message_id or (file_id or ""))
        if industry is not None:
            analysis.candidates.append(
                Candidate(
                    key=industry.key,
                    value=industry.value,
                    quote=sentence,
                    message_id=message_id,
                    file_id=file_id,
                    page=page_no,
                    # 行业同样要挂期间（画像里行业是按年度存的），所以也要参与年度回填
                    year=sentence_year or current_year,
                    order=order,
                    seq=position,
                    pos=0,
                )
            )
            if sentence_year is None and current_year is None:
                pending.append((len(analysis.candidates) - 1, position))

    # 金额出现在所有年份之前（「先金额、后补年度」）：取它之后最近的一次年份。
    if pending and year_events:
        for candidate_index, position in pending:
            later = next((value for pos, value in year_events if pos > position), None)
            if later is not None:
                item = analysis.candidates[candidate_index]
                analysis.candidates[candidate_index] = Candidate(
                    key=item.key,
                    value=item.value,
                    quote=item.quote,
                    message_id=item.message_id,
                    file_id=item.file_id,
                    page=item.page,
                    year=later,
                    unit=item.unit,
                    order=item.order,
                    seq=item.seq,
                    pos=item.pos,
                )

    for item in analysis.candidates:
        if item.period is None:
            analysis.missing_period = item
            break
    return analysis


def _item(candidate: Candidate, current_value: object) -> AssistantItem:
    period = candidate.period or Period(
        start_date=date(candidate.year, 1, 1), end_date=date(candidate.year, 12, 31)
    )
    unit = candidate.unit or ("code" if candidate.key == "industry" else "CNY")
    return AssistantItem(
        key=candidate.key,  # type: ignore[arg-type]
        label=label_of(candidate.key),
        value=candidate.value,
        unit=unit,  # type: ignore[arg-type]
        unit_label=unit_label_of(unit),
        period=period,
        current_value=current_value,  # type: ignore[arg-type]
        evidence=[
            AssistantEvidence(
                message_id=candidate.message_id,
                file_id=candidate.file_id,
                page=candidate.page,
                quote=candidate.quote,
            )
        ],
    )


def _within_budget(
    messages: list[ConversationMessage], file_pages: list[FilePage]
) -> tuple[list[ConversationMessage], list[FilePage], bool]:
    """按预算截取送给模型的上下文（消息**与**附件正文一起算）。

    附件不算进去的话，一页长材料就能把 12,000 字的预算撑爆（M2 在 #92 复审的补充项）。
    超出预算时从最旧的消息/最先的页开始丢，并标记 ``truncated``。
    """

    recent_all = messages[-CONTEXT_MESSAGE_LIMIT:]
    truncated = len(messages) > len(recent_all)

    # 先保证「最近一条消息」一定进上下文；再往前加，最后用剩余预算放材料片段。
    budget = CONTEXT_CHAR_LIMIT
    recent: list[ConversationMessage] = []
    if recent_all:
        last = recent_all[-1]
        if len(last.text) > budget:
            # 单条就超预算：截成前缀，仍然保留（否则模型什么都看不到）
            truncated = True
            recent.append(ConversationMessage(id=last.id, text=last.text[:budget]))
            budget = 0
        else:
            recent.append(last)
            budget -= len(last.text)
        for item in reversed(recent_all[:-1]):
            if len(item.text) > budget:
                truncated = True
                continue
            recent.insert(0, item)
            budget -= len(item.text)

    # 材料按出现顺序放，放不下的截成前缀，而不是整页丢掉。
    pages: list[FilePage] = []
    for page in file_pages:
        if budget <= 0:
            truncated = True
            break
        if len(page.text) <= budget:
            pages.append(page)
            budget -= len(page.text)
        else:
            truncated = True
            pages.append(
                FilePage(
                    file_id=page.file_id,
                    name=page.name,
                    page=page.page,
                    text=page.text[:budget],
                    ocr=page.ocr,
                    order=page.order,
                )
            )
            budget = 0
    return recent, pages, truncated


def _dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """同一 (字段, 期间) 只留一条：聊天与文件都提到了同一事实时，优先保留文件来源。

    文件来源带页码，核对时更具体；没有文件来源才用聊天原话。这样同一条事实不会在
    草稿里出现两遍（M2 在 #92 复审 P1-2）。
    """

    best: dict[tuple[str, str, str], Candidate] = {}
    for item in candidates:
        period = item.period
        key = (
            item.key,
            period.start_date.isoformat() if period else "",
            period.end_date.isoformat() if period else "",
        )
        current = best.get(key)
        if current is None:
            best[key] = item
        elif (item.order, item.seq, item.pos) > (current.order, current.seq, current.pos):
            best[key] = item
        elif (item.order, item.seq, item.pos) == (current.order, current.seq, current.pos):
            if current.file_id is None and item.file_id is not None:
                best[key] = item
    return list(best.values())


def _usage_of(analysis: Analysis) -> AssistantUsage | None:
    """把模型层给的用量转成 wire 形状；规则层（没有 usage）返回 None。"""

    return _usage_of_usage(analysis.usage)


def _usage_of_usage(usage: object | None) -> AssistantUsage | None:
    if usage is None:
        return None
    return AssistantUsage(
        mode="deepseek",
        input_tokens=int(getattr(usage, "prompt_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "completion_tokens", 0) or 0),
        tokens_unknown=bool(getattr(usage, "tokens_unknown", False)),
        elapsed_ms=int(getattr(usage, "elapsed_ms", 0) or 0),
    )


def _model_analysis(
    llm, messages: list[ConversationMessage], file_pages: list[FilePage]
) -> tuple[Analysis | None, object | None]:
    """模型抽取：通过四道校验才采用；任何不合规返回 ``None``（调用方退回规则）。"""

    from .model import ModelExtractionError, extract_with_model

    source = chr(10).join([item.text for item in messages] + [page.text for page in file_pages])
    if not source.strip():
        return None, None
    try:
        extraction = extract_with_model(llm, source)
    except ModelExtractionError as error:
        # 输出不合规也把用量带回去：这次调用已经发生，账不能漏。
        return None, error.usage

    analysis = Analysis()
    order_index = 0
    for item in extraction.candidates:
        # 同一句在多轮里重复出现时，引文应指向**最近**的一次，和规则层的「后者为准」一致
        message_id = next((m.id for m in reversed(messages) if item.quote in m.text), None)
        file_id = page_no = None
        if message_id is None:
            for page in file_pages:
                if item.quote in page.text:
                    file_id, page_no = page.file_id, page.page
                    break
        if message_id is None and file_id is None:
            # 引文校验过了却定位不到来源：宁可退回规则，也不产出没有出处的建议
            return None, extraction.usage
        order_index += 1
        analysis.candidates.append(
            Candidate(
                key=item.key,
                value=item.value if not isinstance(item.value, str) else item.value,
                quote=item.quote,
                message_id=message_id,
                file_id=file_id,
                page=page_no,
                start_date=item.start,
                end_date=item.end,
                unit=item.unit,
                order=order_index,
                seq=order_index,
                pos=order_index,
            )
        )
    analysis.usage = extraction.usage
    return analysis, extraction.usage


def _candidate_key(item: Candidate) -> tuple[object, ...]:
    return (item.key, str(item.value), item.message_id, item.file_id, item.page)


def _fresh_candidates(
    complete: list[Candidate],
    *,
    messages: list[ConversationMessage],
    file_pages: list[FilePage],
    current_message_id: str | None,
    current_file_ids: set[str],
) -> list[Candidate]:
    """本轮真正新增的事实，而不是历史里早就录过的字段。

    历史里已有的完整字段不能触发「已记录」——否则用户先报过一个数，之后每句提问都会
    被回成「已记录研发费用」（M2 在 #92 复审 P1）。判断依据有两条：

    - 来源就是本轮的消息或文件；
    - 或它上一轮还缺年度（pending），正是在本轮补上了年度。
    """

    if not complete:
        return []
    if current_message_id is None and not current_file_ids:
        # 旧调用方拿不到「本轮」标识：保持原行为，把完整字段都当本轮结论。
        return complete

    def from_this_turn(item: Candidate) -> bool:
        if item.message_id is not None:
            return item.message_id == current_message_id
        if item.file_id is not None:
            return item.file_id in current_file_ids
        return False

    history = analyse(
        [item for item in messages if item.id != current_message_id],
        [page for page in file_pages if page.file_id not in current_file_ids],
    )
    pending = {_candidate_key(item) for item in history.candidates if item.period is None}
    return [item for item in complete if from_this_turn(item) or _candidate_key(item) in pending]


def _fresh_missing(
    analysis: Analysis,
    *,
    current_message_id: str | None,
    current_file_ids: set[str],
) -> Candidate | None:
    """本轮**新出现**的缺年度候选；历史遗留的 pending 不再拦截普通对话。

    历史里有一条「研发费用 12 万元」没补年度时，用户下一句问「你能做什么」不应该再被
    追问年度（M2 在 #92 复审 P1）。缺年度追问只对本轮新增的事实生效；历史 pending 仍可
    在用户之后补年度时被回填成完整事实。
    """

    missing = [item for item in analysis.candidates if item.period is None]
    if not missing:
        return None
    if current_message_id is None and not current_file_ids:
        return missing[0]

    def from_this_turn(item: Candidate) -> bool:
        if item.message_id is not None:
            return item.message_id == current_message_id
        if item.file_id is not None:
            return item.file_id in current_file_ids
        return False

    return next((item for item in missing if from_this_turn(item)), None)


def _agent_prompt(tools: list[dict]) -> str:
    """把 MCP ``tools/list`` 的结果写成模型的「工具说明书」。"""

    lines = [
        "你是「惠策协同」的企业画像整理助手。你可以调用 MCP server 提供的工具，"
        "但必须只输出一个 JSON 对象，不要解释、不要 markdown 代码块。",
        "",
        "可用工具（来自 MCP server 的 tools/list）：",
    ]
    for tool in tools:
        lines.append(f"- {tool.get('name')}：{tool.get('description') or ''}")
        schema = tool.get("inputSchema") or {}
        lines.append("  参数 schema：" + json.dumps(schema, ensure_ascii=False))
    lines += [
        "",
        "字段键只能取：" + "、".join(f"{key}（{label}）" for key, label in FACT_LABELS.items()) + "。",
        "quote 必须逐字复制原文；缺 key/value/unit/period/quote 的字段不要调用工具，"
        "缺年度就用 clarify 追问。",
        "",
        "调用工具时输出：{\"action\": \"<工具名>\", \"arguments\": {...}}",
        "信息不齐时输出：{\"action\": \"clarify\", \"question\": \"...\"}",
        "source 参数由 host 注入，不要自己填。",
    ]
    return "\n".join(lines)


#: 上下文预算截断时，给用户的显式提示（M2 在 #92 复审 P1）。
_TRUNCATED_NOTICE = "（较早的对话超出上下文预算，已被截断；若刚提到的信息没有出现在草稿里，请再补充一次。）"


def _agent_summary(
    llm,
    *,
    text: str,
    messages: list[ConversationMessage],
    file_pages: list[FilePage],
    current_values: dict[tuple[str, str], object],
) -> tuple[AssistantReply | None, object | None]:
    """模型主导的 `@惠说惠做`：模型先判信息是否齐全，再调工具或追问。

    返回 ``(reply, usage)``；解析失败返回 ``None``，由调用方退回规则三态（用量照带）。
    """

    from datetime import date as _date

    from ..errors import ApiProblem
    from ..mcp.client import McpError, call_tool, list_tools
    from .model import ModelExtractionError, ModelUsageLike, _parse_json

    try:
        tools = list_tools()
    except McpError:
        return None, None

    trimmed, trimmed_pages, truncated = _within_budget(messages, file_pages)

    # 与规则层同一个顺序：轮次 → 消息优先 → 文件次序 → 页码。直接「消息全部在前、
    # 文件全部在后」会把交错场景的上下文年份排错（MCP 的期间校验依赖这个顺序）。
    blocks: list[tuple[tuple[int, int, int, int], str]] = []
    for index, item in enumerate(trimmed):
        order = item.order if item.order is not None else index
        blocks.append(((order, 0, 0, 0), item.text))
    for file_index, page in enumerate(trimmed_pages):
        blocks.append(((page.order, 1, file_index, page.page), page.text))
    blocks.sort(key=lambda block: block[0])
    source = "\n".join(text for _, text in blocks)
    if not source.strip():
        return None, None

    # 用**预算内的全部用户原话**，而不是最近 6 条：用户先说事实、隔几句再 @ 整理时，
    # 模型不能看不到那条事实（M2 在 #92 复审 P1）。
    transcript = "\n".join("用户：" + item.text for item in trimmed)
    materials = "\n".join(
        f"[{page.name} 第{page.page}页] {page.text}" for page in trimmed_pages
    )
    notice = (
        "注意：较早的对话因上下文预算已被截断，以下不是全部历史。\n"
        if truncated
        else ""
    )
    user = (
        notice
        + ("对话内容：\n" + transcript + "\n\n" if transcript else "")
        + ("材料：\n" + materials + "\n\n" if materials else "")
        + "本轮用户："
        + text
    )

    try:
        result = llm.complete(system=_agent_prompt(tools), user=user, max_tokens=900)
    except ApiProblem:
        return None, ModelUsageLike(0, 0, tokens_unknown=True)

    usage = ModelUsageLike(
        prompt_tokens=int(getattr(result, "prompt_tokens", 0) or 0),
        completion_tokens=int(getattr(result, "completion_tokens", 0) or 0),
        tokens_unknown=not getattr(result, "usage_known", True),
        elapsed_ms=int(getattr(result, "elapsed_ms", 0) or 0),
    )
    try:
        payload = _parse_json(getattr(result, "text", "") or "")
    except ModelExtractionError:
        return None, usage

    action = payload.get("action")
    if action == "clarify":
        question = str(payload.get("question") or "").strip()
        if not question:
            return None, usage
        return (
            AssistantReply(
                kind="clarification",
                text=question + ("\n" + _TRUNCATED_NOTICE if truncated else ""),
                questions=[question],
                usage=_usage_of_usage(usage),
                truncated=truncated,
            ),
            usage,
        )

    # 兼容两种旧输出（只给 items，或 action 与 items 平级）；工具名必须来自 MCP 的 tools/list
    if action is None and "items" in payload:
        action = "build_profile_draft"
    arguments = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else None
    if arguments is None and "items" in payload:
        arguments = {"items": payload.get("items")}
    names = {str(tool.get("name")) for tool in tools}
    if action not in names or arguments is None:
        return None, usage

    arguments = dict(arguments)
    # 原文由 host 注入：模型只负责挑字段，不负责搬运校验依据
    arguments["source"] = source
    try:
        tool_result = call_tool(str(action), arguments)
    except McpError:
        return None, usage

    raw_items = tool_result.get("items")
    if not isinstance(raw_items, list):
        return None, usage
    located: list[Candidate] = []
    for index, item in enumerate(raw_items):
        try:
            key = str(item["key"])
            value = item["value"]
            unit = str(item["unit"])
            quote = str(item["quote"])
            start = _date.fromisoformat(str(item["start"]))
            end = _date.fromisoformat(str(item["end"]))
        except (KeyError, TypeError, ValueError):
            return None, usage
        message_id = next(
            (m.id for m in reversed(trimmed) if quote in m.text), None
        )
        file_id = page_no = None
        if message_id is None:
            for page in reversed(trimmed_pages):
                if quote in page.text:
                    file_id, page_no = page.file_id, page.page
                    break
        if message_id is None and file_id is None:
            return None, usage
        located.append(
            Candidate(
                key=key,
                value=value,
                quote=quote,
                message_id=message_id,
                file_id=file_id,
                page=page_no,
                start_date=start,
                end_date=end,
                unit=unit,
                order=index,
                seq=index,
                pos=index,
            )
        )

    complete = _dedupe(located)
    if not complete:
        return None, usage
    items = [
        _item(
            item,
            current_values.get(
                (item.key, item.period.start_date.isoformat() if item.period else "")
            ),
        )
        for item in complete
    ]
    return (
        AssistantReply(
            kind="profile_draft",
            text="已整理出画像草稿，点击卡片核对并保存。"
            + ("\n" + _TRUNCATED_NOTICE if truncated else ""),
            items=items,
            usage=_usage_of_usage(usage),
            truncated=truncated,
        ),
        usage,
    )


def _merge_reply_usage(*parts: AssistantUsage | None) -> AssistantUsage | None:
    """一轮里可能调用两次模型（抽取 + 对话），账要合并记，未知状态不能互相覆盖。"""

    present = [part for part in parts if part is not None]
    if not present:
        return None
    if len(present) == 1:
        return present[0]
    return AssistantUsage(
        mode="deepseek",
        input_tokens=sum(part.input_tokens for part in present),
        output_tokens=sum(part.output_tokens for part in present),
        tokens_unknown=any(part.tokens_unknown for part in present),
        elapsed_ms=sum(part.elapsed_ms for part in present),
    )


def build_reply(
    *,
    text: str,
    messages: list[ConversationMessage],
    current_values: dict[tuple[str, str], object],
    file_pages: list[FilePage] | None = None,
    llm=None,
    conversation: list[ConversationMessage] | None = None,
    current_message_id: str | None = None,
    current_file_ids: set[str] | None = None,
) -> AssistantReply:
    """一轮对话的结论。``current_values`` 是画像里同 (key, 期间) 的现成值，用于「原值」。

    ``llm`` 只在 ``deepseek`` 模式传入：模型先试，不合规就退回规则（规则永远可跑）。
    ``conversation`` 是普通对话的上下文（含助手上一轮的回答）；``messages`` 仍只含用户
    消息，供字段抽取使用。``current_message_id`` / ``current_file_ids`` 用来区分「本轮
    新增」与「历史已有」。
    """

    summarising = wants_summary(text)

    # `@惠说惠做`：模型拿着工具说明书先判信息是否齐全，再调工具出草稿（MCP 式）。
    # 解析失败/模型不可用时退回下面的规则三态；那次调用的用量仍要回传。
    agent_usage = None
    if summarising and llm is not None and getattr(llm, "mode", "fixture") == "deepseek":
        agent_reply, agent_usage = _agent_summary(
            llm,
            text=text,
            messages=messages,
            file_pages=file_pages or [],
            current_values=current_values,
        )
        if agent_reply is not None:
            return agent_reply

    analysis = None
    model_usage = None
    trimmed, trimmed_pages, truncated = _within_budget(messages, file_pages or [])
    if summarising and agent_usage is not None:
        # 工具调用已经花过一次：退回规则层，不再额外调用抽取模型
        analysis = analyse(messages, file_pages)
        analysis.usage = agent_usage
    elif llm is not None and getattr(llm, "mode", "fixture") == "deepseek":
        analysis, model_usage = _model_analysis(llm, trimmed, trimmed_pages)
    if analysis is None:
        analysis = analyse(messages, file_pages)
        analysis.usage = model_usage

    missing = _fresh_missing(
        analysis,
        current_message_id=current_message_id,
        current_file_ids=set(current_file_ids or ()),
    )
    if missing is None and summarising:
        # 用户明确要求整理时，历史里缺年度的事实也该先问清楚（不是普通提问）
        missing = analysis.missing_period
    if missing is not None:
        name = label_of(missing.key)
        return AssistantReply(
            kind="clarification",
            text=f"这笔{name}属于哪个年度？请回复具体年度（例如“2026年”）。",
            questions=[f"{name}属于哪个年度？"],
            usage=_usage_of(analysis),
        )

    complete = _dedupe(analysis.complete)
    if summarising:
        if not complete:
            return AssistantReply(
                kind="reply",
                text="请先说说企业情况，比如“2026 年研发费用 120 万元”，我再帮你整理。",
                usage=_usage_of(analysis),
            )
        items = [
            _item(item, current_values.get((item.key, item.period.start_date.isoformat() if item.period else "")))
            for item in complete
        ]
        return AssistantReply(
            kind="profile_draft",
            text="已整理出画像草稿，点击卡片核对并保存。",
            items=items,
            usage=_usage_of(analysis),
            truncated=truncated,
        )

    fresh = _fresh_candidates(
        complete,
        messages=messages,
        file_pages=file_pages or [],
        current_message_id=current_message_id,
        current_file_ids=set(current_file_ids or ()),
    )
    if fresh:
        names = "、".join(dict.fromkeys(label_of(item.key) for item in fresh))
        return AssistantReply(
            kind="reply",
            text=f"已记录{names}。需要整理画像时，请发送“{SUMMARIZE_MENTION}”。",
            usage=_usage_of(analysis),
            truncated=truncated,
        )

    # 普通对话（不是整理、也没读到本轮新增的可填字段）：让模型按用户的问题作答。
    # 历史里已有的画像信息不构成「本轮已记录」，否则先报过数的用户之后每句提问
    # 都会被回成回执（M2 在 #92 复审 P1）。
    chat_text: str | None = None
    chat_usage = None
    transcript = conversation if conversation is not None else messages
    if text.strip() and llm is not None and getattr(llm, "mode", "fixture") == "deepseek":
        from .model import chat_reply

        chat_text, chat_usage = chat_reply(llm, transcript, text)

    # 抽取与对话可能各调用一次模型：两笔用量合并记账，未知状态取并集。
    usage = _merge_reply_usage(_usage_of(analysis), _usage_of_usage(chat_usage))
    if chat_text:
        return AssistantReply(
            kind="reply",
            text=chat_text,
            usage=usage,
        )

    # 模型不可用（或 fixture）时的兜底：说清能做什么，不假装理解用户的问题。
    return AssistantReply(
        kind="reply",
        text=(
            "我是企业政策核对助手：可以帮你整理企业画像（研发费用、营业收入、人数等）、"
            "查看已发布政策的要求，并提示还缺哪些材料。"
            "当前模型暂不可用，只能先做画像整理：可以说“2026 年研发费用 120 万元”，"
            f"或发送“{SUMMARIZE_MENTION}”让我整理已有内容。"
        ),
        usage=usage,
    )
