"""条件 AST 的校验与确定性求值（FR-01 / FR-04）。

两条纪律：

* **判断只由规则做**，不调用模型；同一组事实与同一个 AST 永远得到同一个结论。
* **未知不等于零**：事实缺失或值为 null 一律得到 ``insufficient_evidence``，绝不
  因为「看起来差不多」而判为满足。行业排除这类硬性条件一旦命中就是
  ``not_satisfied``，不会被相似度或其它软性条件抵消。

金额与人数统一用 :class:`decimal.Decimal` 计算，避免浮点误差把「等于 300 万」判成
「超过 300 万」。本模块不产生 ``conflict``：条款冲突来自人工标注的
``reviewFinding=conflict``，由评估服务直接置为冲突并禁止发布。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping

RULE_VERSION = "rule:criteria@1"

COMPARATORS = ("lt", "lte", "eq", "gte", "gt", "ne")

#: 每个事实键唯一允许的单位（契约 ``FactUnit`` 与 ``002`` 迁移的 check 一致）。
FACT_UNITS: Mapping[str, str] = {
    "region": "code",
    "industry": "code",
    "establishedDate": "date",
    "taxableIncome": "CNY",
    "rdExpense": "CNY",
    "assetsStart": "CNY",
    "assetsEnd": "CNY",
    "employeeCountStart": "person",
    "employeeCountEnd": "person",
    "rdActivity": "boolean",
    # 2026-10-28 扩展（rc.3）：地方通知用的事实。增量与占比按「预计算事实」处理，
    # 由标注方给出算好的数值，规则引擎只做 compare，不新增 delta / ratio 算子。
    "revenue": "CNY",
    "equityFinancing": "CNY",
    "rdExpenseIncrease": "CNY",
    "rdExpenseRevenueRatio": "ratio",
    "rdAddDeductionClaimed": "boolean",
    "creditRecord": "boolean",
    # 2026-10-29 扩展（rc.4）：细分市场条款用的事实。年限是相对量，同一份企业快照
    # 在不同年份重算会得到不同结论、不可复现，因此记的是「开始从事之日」这个日期，
    # 判断交给 date 算子；与 establishedDate 的口径一致。法人资格是企业自述的布尔值。
    "specificMarketSince": "date",
    "independentLegalEntity": "boolean",
}

NUMERIC_KEYS = frozenset(
    {
        "taxableIncome",
        "rdExpense",
        "assetsStart",
        "assetsEnd",
        "employeeCountStart",
        "employeeCountEnd",
        "revenue",
        "equityFinancing",
        "rdExpenseIncrease",
        "rdExpenseRevenueRatio",
    }
)
CODE_KEYS = frozenset({"region", "industry"})
BOOLEAN_KEYS = frozenset(
    {"rdActivity", "rdAddDeductionClaimed", "creditRecord", "independentLegalEntity"}
)
#: 日期类事实：只能由 ``date`` 算子比较，不能写进 ``compare``。
DATE_KEYS = frozenset({"establishedDate", "specificMarketSince"})

QUARTERLY_METRICS: Mapping[str, tuple[str, str, str]] = {
    # metric -> (起始键, 结束键, 单位)
    "employeeCount": ("employeeCountStart", "employeeCountEnd", "person"),
    "assets": ("assetsStart", "assetsEnd", "CNY"),
}

_DECIMAL_RE = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]{1,6})?$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MAX_DEPTH = 8
MAX_NODES = 200
MANUAL_REVIEW_REASON_MAX = 200

SATISFIED = "satisfied"
NOT_SATISFIED = "not_satisfied"
INSUFFICIENT = "insufficient_evidence"
CONFLICT = "conflict"


# --------------------------------------------------------------------- 问题模型


@dataclass(frozen=True, slots=True)
class Problem:
    """AST 校验问题。``path`` 是 JSON Pointer 风格的位置，便于前端定位。"""

    code: str
    message: str
    path: str = ""


@dataclass(frozen=True, slots=True)
class FactSnapshot:
    """参与求值的一条事实。``value=None`` 表示「未知」。"""

    key: str
    period_start: date
    period_end: date
    unit: str
    value: Decimal | date | str | bool | None

    @property
    def ref(self) -> tuple[str, date, date]:
        return (self.key, self.period_start, self.period_end)

    @property
    def known(self) -> bool:
        return self.value is not None


class FactTable:
    """按 (key, 期间) 索引的事实表；同键同期间重复时以先出现的为准。"""

    def __init__(self, facts: Iterable[FactSnapshot]) -> None:
        self._rows: dict[tuple[str, date, date], FactSnapshot] = {}
        for fact in facts:
            self._rows.setdefault(fact.ref, fact)

    def get(self, key: str, start: date, end: date) -> FactSnapshot | None:
        return self._rows.get((key, start, end))

    def values(self) -> list[FactSnapshot]:
        return list(self._rows.values())


@dataclass(slots=True)
class Evaluation:
    """一次条件求值的结果；字段与契约 ``CriterionResult`` 对应。"""

    result: str
    reason: str
    fact_refs: list[tuple[str, date, date]]
    missing: list[tuple[str, date, date]]
    calculation: dict[str, Any] | None = None


# ------------------------------------------------------------------ 结构校验


def validate_expression(expression: Any) -> list[Problem]:
    """校验 AST 的结构与语义；空列表表示可以入库。

    ``MAX_NODES`` 是**整棵表达式**的节点总数上限，不只限制某个 and/or 的直接子项
    数：单层 200 个子项、每层再套 200 个，展开后是天文数字，只按单层限制等于没有
    限制，所以先整体计数，超限直接拒绝。
    """
    problems: list[Problem] = []
    if _exceeds_node_budget(expression):
        return [
            Problem(
                "EXPRESSION_TOO_LARGE",
                f"整棵表达式的节点总数不能超过 {MAX_NODES} 个。",
                "",
            )
        ]
    _validate_node(expression, problems, path="", depth=0)
    return problems


def _sub_expressions(node: Any) -> list[Any]:
    """一个节点直接包含的子表达式。

    AST 的嵌套形态只在这一处声明：新增带子表达式的算子时改这里，节点预算与引用收集
    都会跟着生效，不会出现「校验认得了、预算数不到」的漏洞。
    """

    if not isinstance(node, dict):
        return []
    op = node.get("op")
    if op in ("and", "or"):
        children = node.get("children")
        return children if isinstance(children, list) else []
    if op == "not":
        child = node.get("child")
        return [child] if child is not None else []
    return []


def _exceeds_node_budget(root: Any) -> bool:
    """节点数超出 ``MAX_NODES`` 立即返回，不对超大表达式做完整遍历。

    用显式栈而不是递归：``not`` 串成的长链在递归实现里会先撞上 Python 的递归上限，
    这里只关心「是否超限」，不需要精确计数。
    """

    count = 0
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        count += 1
        if count > MAX_NODES:
            return True
        stack.extend(_sub_expressions(node))
    return False


def _validate_node(node: Any, problems: list[Problem], *, path: str, depth: int) -> None:
    if depth > MAX_DEPTH:
        problems.append(Problem("EXPRESSION_TOO_DEEP", f"条件嵌套不能超过 {MAX_DEPTH} 层。", path))
        return

    if not isinstance(node, dict):
        problems.append(Problem("EXPRESSION_SHAPE", "条件必须是对象。", path))
        return

    op = node.get("op")
    handler = {
        "and": _validate_and,
        "or": _validate_and,
        "not": _validate_not,
        "compare": _validate_compare,
        "date": _validate_date_node,
        "industry_exclusion": _validate_industry_exclusion,
        "quarterly_average": _validate_quarterly_average,
        "manual_review": _validate_manual_review,
    }.get(op)
    if handler is None:
        problems.append(
            Problem("EXPRESSION_OP_UNKNOWN", "条件算子不在契约枚举内。", _join(path, "op"))
        )
        return
    handler(node, problems, path=path, depth=depth)


def _validate_and(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    children = node.get("children")
    if not isinstance(children, list) or len(children) < 2:
        problems.append(
            Problem("EXPRESSION_CHILDREN", "and/or 至少需要两个子条件。", _join(path, "children"))
        )
        return
    # 子项数量不在这里单独限制：:func:`validate_expression` 的整树节点预算已经覆盖，
    # 单层再设一次上限只会给出「单层没超、整树超了」的误判空间。
    for index, child in enumerate(children):
        _validate_node(child, problems, path=_join(path, "children", index), depth=depth + 1)


def _validate_not(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    if "child" not in node:
        problems.append(Problem("EXPRESSION_CHILD", "not 需要一个 child。", _join(path, "child")))
        return
    _validate_node(node["child"], problems, path=_join(path, "child"), depth=depth + 1)


def _validate_period(node: dict, problems: list[Problem], *, path: str) -> tuple[date, date] | None:
    period = node.get("period")
    if period == "assessment":
        return None
    if not isinstance(period, dict):
        problems.append(Problem("EXPRESSION_PERIOD", "period 必须是 assessment 或起止日期。", _join(path, "period")))
        return None
    start = _as_date(period.get("startDate"))
    end = _as_date(period.get("endDate"))
    if start is None or end is None:
        problems.append(Problem("EXPRESSION_PERIOD", "period 的起止日期不是合法日期。", _join(path, "period")))
        return None
    if end < start:
        problems.append(Problem("EXPRESSION_PERIOD", "period 的结束日期不能早于开始日期。", _join(path, "period")))
        return None
    return start, end


def _validate_compare(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    key = node.get("factKey")
    if key not in FACT_UNITS:
        problems.append(Problem("EXPRESSION_FACT_KEY", "条件引用了未定义的事实键。", _join(path, "factKey")))
        return
    _validate_period(node, problems, path=path)

    comparator = node.get("comparator")
    if comparator not in COMPARATORS:
        problems.append(Problem("EXPRESSION_COMPARATOR", "比较符不在契约枚举内。", _join(path, "comparator")))
        return

    unit = node.get("unit")
    expected = FACT_UNITS[key]
    if unit != expected:
        problems.append(
            Problem(
                "EXPRESSION_UNIT",
                f"事实 {key} 的单位必须是 {expected}。",
                _join(path, "unit"),
            )
        )
        return

    value = node.get("value")
    if expected in ("CNY", "person", "ratio"):
        if not isinstance(value, str) or not _DECIMAL_RE.match(value):
            problems.append(Problem("EXPRESSION_VALUE", "数值条件的取值必须是十进制字符串。", _join(path, "value")))
            return
        # 金额键允许负数：``rdExpenseIncrease`` 是「本年减上年」的增量，下降时为负。
        if expected == "person" and value.startswith("-"):
            problems.append(Problem("EXPRESSION_VALUE", "人数不能为负数。", _join(path, "value")))
        elif expected == "ratio" and value.startswith("-"):
            problems.append(Problem("EXPRESSION_VALUE", "比例不能为负数。", _join(path, "value")))

    elif expected == "code":
        if not isinstance(value, str) or not value.strip():
            problems.append(Problem("EXPRESSION_VALUE", "代码类条件的取值必须是非空字符串。", _join(path, "value")))
            return
        if comparator not in ("eq", "ne"):
            problems.append(
                Problem("EXPRESSION_COMPARATOR", "代码类条件只允许 eq / ne。", _join(path, "comparator"))
            )
    elif expected == "boolean":
        if not isinstance(value, bool):
            problems.append(Problem("EXPRESSION_VALUE", "布尔条件的取值必须是 true / false。", _join(path, "value")))
            return
        if comparator not in ("eq", "ne"):
            problems.append(
                Problem("EXPRESSION_COMPARATOR", "布尔条件只允许 eq / ne。", _join(path, "comparator"))
            )
    elif expected == "date":  # pragma: no cover - anchoredDate 由 date 算子表达
        problems.append(Problem("EXPRESSION_OP", "日期事实请使用 date 算子。", path))


def _validate_date_node(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    if node.get("factKey") not in DATE_KEYS:
        problems.append(
            Problem(
                "EXPRESSION_FACT_KEY",
                "date 算子只接受日期类事实（establishedDate / specificMarketSince）。",
                _join(path, "factKey"),
            )
        )
    _validate_period(node, problems, path=path)
    if node.get("comparator") not in COMPARATORS:
        problems.append(Problem("EXPRESSION_COMPARATOR", "比较符不在契约枚举内。", _join(path, "comparator")))
    value = _as_date(node.get("value"))
    if value is None:
        problems.append(Problem("EXPRESSION_VALUE", "date 条件的取值必须是 YYYY-MM-DD。", _join(path, "value")))


def _validate_industry_exclusion(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    if node.get("factKey") != "industry":
        problems.append(
            Problem("EXPRESSION_FACT_KEY", "industry_exclusion 只接受 industry。", _join(path, "factKey"))
        )
    _validate_period(node, problems, path=path)
    excluded = node.get("excluded")
    if not isinstance(excluded, list) or not excluded:
        problems.append(
            Problem("EXPRESSION_EXCLUDED", "排除清单至少需要一项。", _join(path, "excluded"))
        )
        return
    seen: set[str] = set()
    for index, item in enumerate(excluded):
        if not isinstance(item, str) or not item.strip():
            problems.append(
                Problem("EXPRESSION_EXCLUDED", "排除清单的每一项都必须是非空字符串。", _join(path, "excluded", index))
            )
            continue
        if item in seen:
            problems.append(
                Problem("EXPRESSION_EXCLUDED", "排除清单不能有重复项。", _join(path, "excluded", index))
            )
        seen.add(item)


def _validate_quarterly_average(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    metric = node.get("metric")
    if metric not in QUARTERLY_METRICS:
        problems.append(Problem("EXPRESSION_METRIC", "季度平均只支持 employeeCount / assets。", _join(path, "metric")))
        return
    _, _, expected_unit = QUARTERLY_METRICS[metric]
    if node.get("unit") != expected_unit:
        problems.append(
            Problem("EXPRESSION_UNIT", f"指标 {metric} 的单位必须是 {expected_unit}。", _join(path, "unit"))
        )
    if node.get("comparator") not in COMPARATORS:
        problems.append(Problem("EXPRESSION_COMPARATOR", "比较符不在契约枚举内。", _join(path, "comparator")))
    value = node.get("value")
    if not isinstance(value, str) or not _DECIMAL_RE.match(value):
        problems.append(Problem("EXPRESSION_VALUE", "季度平均的取值必须是十进制字符串。", _join(path, "value")))

    period = _validate_period(node, problems, path=path)
    if period is not None and not _is_full_natural_year(*period):
        problems.append(
            Problem("EXPRESSION_PERIOD", "季度平均只支持完整自然年度。", _join(path, "period"))
        )


def _validate_manual_review(node: dict, problems: list[Problem], *, path: str, depth: int) -> None:
    """人工核查条款：只带一个说明，不带事实、不带期间。

    允许它进表达式是因为「这条判不了」本身就是要落库的结论——否则标注方只能在
    「硬写一个大概率错的表达式」和「退回待核实、整版政策发不出去」之间二选一。
    ``reason`` 会原样回显到判断理由里，所以必须有内容、有长度上限，不能是一句空话。
    """

    reason = node.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        problems.append(
            Problem("EXPRESSION_REASON", "manual_review 必须写明需要人工核查什么。", _join(path, "reason"))
        )
        return
    if len(reason) > MANUAL_REVIEW_REASON_MAX:
        problems.append(
            Problem(
                "EXPRESSION_REASON",
                f"manual_review 的说明不能超过 {MANUAL_REVIEW_REASON_MAX} 字。",
                _join(path, "reason"),
            )
        )
    extra = set(node) - {"op", "reason"}
    if extra:
        problems.append(
            Problem(
                "EXPRESSION_SHAPE",
                "manual_review 只接受 op 与 reason。",
                path,
            )
        )


# ------------------------------------------------------------------ 事实引用


def referenced_facts(expression: Any, *, period: tuple[date, date] | None) -> list[tuple[str, date, date]]:
    """列出表达式求值所依赖的事实；顺序稳定且去重。"""
    refs: list[tuple[str, date, date]] = []
    _collect_refs(expression, period=period, out=refs)
    return refs


def _collect_refs(
    node: Any, *, period: tuple[date, date] | None, out: list[tuple[str, date, date]]
) -> None:
    if not isinstance(node, dict):
        return
    op = node.get("op")
    children = _sub_expressions(node)
    if children:
        for child in children:
            _collect_refs(child, period=period, out=out)
        return
    if op in ("compare", "date", "industry_exclusion"):
        span = _node_period(node, period)
        if span is not None:
            _push(out, (str(node.get("factKey")), span[0], span[1]))
        return
    if op == "quarterly_average":
        metric = node.get("metric")
        if metric not in QUARTERLY_METRICS:
            return
        start_key, end_key, _ = QUARTERLY_METRICS[metric]
        year = _natural_year_of(node, period)
        if year is None:
            return
        for quarter_start, quarter_end in quarters_of(year):
            _push(out, (start_key, quarter_start, quarter_end))
            _push(out, (end_key, quarter_start, quarter_end))


def _push(out: list[tuple[str, date, date]], ref: tuple[str, date, date]) -> None:
    if ref not in out:
        out.append(ref)


# --------------------------------------------------------------------- 求值


def evaluate_expression(
    expression: Any, facts: FactTable, *, period: tuple[date, date]
) -> Evaluation:
    """按四态求值。``period`` 是本次评估期间，用于 ``period=assessment`` 的条件。"""
    return _evaluate(expression, facts, period=period)


def _evaluate(node: Any, facts: FactTable, *, period: tuple[date, date]) -> Evaluation:
    if not isinstance(node, dict):
        return Evaluation(CONFLICT, "条件结构损坏，无法判断。", [], [])

    op = node.get("op")
    if op in ("and", "or"):
        return _evaluate_boolean(op, node, facts, period=period)
    if op == "not":
        inner = _evaluate(node.get("child"), facts, period=period)
        # 取反只翻转结论；子条件已定性时补事实改变不了结论，缺失事实到此为止。
        if inner.result == SATISFIED:
            return Evaluation(NOT_SATISFIED, "取反后不成立：" + inner.reason, inner.fact_refs, [], inner.calculation)
        if inner.result == NOT_SATISFIED:
            return Evaluation(SATISFIED, "取反后成立：" + inner.reason, inner.fact_refs, [], inner.calculation)
        return inner
    if op == "compare":
        return _evaluate_compare(node, facts, period=period)
    if op == "date":
        return _evaluate_date(node, facts, period=period)
    if op == "industry_exclusion":
        return _evaluate_industry_exclusion(node, facts, period=period)
    if op == "quarterly_average":
        return _evaluate_quarterly_average(node, facts, period=period)
    if op == "manual_review":
        # 不是「未知事实」，是「这条按政策口径本就不由程序判」：照样落在
        # insufficient_evidence 上，让上层 AND 整体降级，绝不当成满足放行。
        reason = str(node.get("reason") or "").strip()
        return Evaluation(
            INSUFFICIENT,
            f"本条须人工核查：{reason}" if reason else "本条须人工核查。",
            [],
            [],
        )
    return Evaluation(CONFLICT, "条件算子不在契约枚举内，无法判断。", [], [])


def _evaluate_boolean(
    op: str, node: dict, facts: FactTable, *, period: tuple[date, date]
) -> Evaluation:
    results = [_evaluate(child, facts, period=period) for child in node.get("children") or []]
    fact_refs = _merge([item.fact_refs for item in results])

    # 缺失事实只来自尚未定性的子条件：整棵表达式一旦定了性（成立、不成立、冲突），
    # 补事实也改变不了结论；仍悬着时，已成立的分支与已判不成立的分支同样不计入，
    # 因为结论只取决于那些 INSUFFICIENT 的子项。这样 ``missing`` 始终是「挡住结论的事实」。
    def undecided_missing() -> list[tuple[str, date, date]]:
        return _merge([item.missing for item in results if item.result == INSUFFICIENT])

    # 冲突最先检测并向上传播，OR 成立也不能把它掩盖（实现约定 2.2）。
    for item in results:
        if item.result == CONFLICT:
            return Evaluation(CONFLICT, item.reason, fact_refs, [])

    if op == "and":
        # 硬性条件优先：任何一个子条件已判定不成立，整体就不成立，缺事实不能掩盖它。
        for item in results:
            if item.result == NOT_SATISFIED:
                return Evaluation(NOT_SATISFIED, item.reason, fact_refs, [])
        for item in results:
            if item.result == INSUFFICIENT:
                return Evaluation(INSUFFICIENT, item.reason, fact_refs, undecided_missing())
        return Evaluation(SATISFIED, "全部子条件成立。", fact_refs, [])

    children = node.get("children") or []
    for index, item in enumerate(results):
        if item.result == SATISFIED:
            overlap = _boundary_overlap(children, results, index, facts, period=period)
            if overlap is not None:
                satisfied_index, stricter_index = overlap
                return Evaluation(
                    INSUFFICIENT,
                    f"边界重叠：第 {satisfied_index + 1} 支成立，但第 {stricter_index + 1} 支"
                    "在另一指标上有更严格的要求且不成立，无法确定应按哪一档判定，需人工确认。",
                    fact_refs,
                    [],
                )
            return Evaluation(SATISFIED, item.reason, fact_refs, [])
    for item in results:
        if item.result == INSUFFICIENT:
            return Evaluation(INSUFFICIENT, item.reason, fact_refs, undecided_missing())
    reason = results[0].reason if results else "没有子条件成立。"
    return Evaluation(NOT_SATISFIED, reason, fact_refs, [])


_LOWER_COMPARATORS = ("gt", "gte")
_UPPER_COMPARATORS = ("lt", "lte")


def _boundary_overlap(
    children: list[Any],
    results: list[Evaluation],
    satisfied_index: int,
    facts: FactTable,
    *,
    period: tuple[date, date],
) -> tuple[int, int] | None:
    """成立的那一支旁边，是否还压着一支「落在区间内、要求更严却不成立」的分支。

    档位表写成 ``or`` 时，相邻两档在交界点会同时接住同一个企业（例如「5,000 万元
    以下 5%」与「5,000 万元至 2 亿元 4%」），而 AST 表达不出「按更严的档判定」：
    企业恰好落在交界、只满足较松的一档时，直接返回成立会把档判松了。这种情况既
    可能落在 ``satisfied`` 上（较严的一档不成立），也可能两支同时成立（结论本来就
    对，不必降级），所以只在「较严的一档确实不成立」时降级，交给人工确认档位。

    只有确认两支是同一分档键上**上下界相接**的相邻两档（方向相反、边界值相同、期间
    相同）才降级：「比例 ≥5% 或 比例 ≥4%」这类普通并列里，较严的一支不成立是常态，
    结论本来就是成立，不能拖进人工；「收入 ≤1 亿 5% 或 收入 ≥5,000 万 4%」是两个区间
    重叠的并列选项，企业落在重叠区内部也不该降级。

    成立支本身是嵌套 ``or`` 时，只取其中成立的子支做对照——不成立的子支解释不了这条
    为什么成立，并进来反而会把「靠另一支达标」误判成档位重叠。不成立的候选支正好相反：
    整支都没成立，说明每个子支都不成立，所以逐个子支检查，哪一支落在交界点上、又有更严
    的要求没达到，就降级。
    """

    if len(children) != len(results):
        return None
    satisfied = [index for index, item in enumerate(results) if item.result == SATISFIED]
    if len(satisfied) > 1:
        # 有两条以上并列支成立时，企业本来就有别的路径达标，档位怎么算都不改变结论；
        # 而且「先碰到哪一支」会和书写顺序挂上钩，同一条条件换个次序结论就变。
        return None
    references = _satisfied_groups(children[satisfied_index], facts, period=period)
    if not references:
        return None

    candidates = [
        [] if index == satisfied_index else _failed_groups(child, facts, period=period)
        for index, child in enumerate(children)
    ]
    split_keys = _split_keys([leaves for groups in candidates for leaves in groups] + references)

    for index, item in enumerate(results):
        if index == satisfied_index or item.result != NOT_SATISFIED:
            continue
        for candidate in candidates[index]:
            for reference in references:
                if not _is_adjacent_tier(candidate, reference, period=period):
                    continue
                if _unmet_stricter(
                    candidate, reference, facts, period=period, split_keys=split_keys
                ):
                    return satisfied_index, index
    return None


def _satisfied_groups(
    node: Any, facts: FactTable, *, period: tuple[date, date]
) -> list[list[dict]]:
    """一条成立的分支，展开成「能解释它成立」的若干组叶子；展开不出来返回空列表。

    普通 ``and``/原子只有一组；嵌套 ``or`` 只取其中成立的子支，并递归展开。
    """

    leaves = _and_leaves(node, facts, period=period)
    if leaves is not None:
        return [leaves]
    if isinstance(node, dict) and node.get("op") == "or":
        groups: list[list[dict]] = []
        for child in node.get("children") or []:
            if _evaluate(child, facts, period=period).result != SATISFIED:
                continue
            groups.extend(_satisfied_groups(child, facts, period=period))
        return groups
    return []


def _failed_groups(
    node: Any, facts: FactTable, *, period: tuple[date, date]
) -> list[list[dict]]:
    """一条不成立的分支，展开成它的全部叶子组；展开不出来返回空列表。

    整条 ``or`` 都不成立意味着每个子支都不成立，所以不筛子支——逐组检查，由
    ``_unmet_stricter`` 判定哪一组才是「落在交界点、要求更严却没达到」。
    """

    leaves = _and_leaves(node, facts, period=period)
    if leaves is not None:
        return [leaves]
    if isinstance(node, dict) and node.get("op") == "or":
        groups: list[list[dict]] = []
        for child in node.get("children") or []:
            groups.extend(_failed_groups(child, facts, period=period))
        return groups
    return []


def _and_leaves(
    node: Any, facts: FactTable, *, period: tuple[date, date]
) -> list[dict] | None:
    """把一个 ``and`` 组展开成叶子条件；展开不了返回 ``None``。

    组里嵌着的 ``or``：已成立时不影响这一档怎么判，直接略过（「比例 ≥5% 且（有专利
    或有软著）」里的括号条件对已满足的企业来说就是个恒真项）；没成立时这一组失败的
    原因说不清，返回 ``None``。``not`` 一律不展开——它没有可以对照的方向。
    """

    if not isinstance(node, dict):
        return None
    op = node.get("op")
    if op == "and":
        leaves: list[dict] = []
        for child in node.get("children") or []:
            if isinstance(child, dict) and child.get("op") == "or":
                if _evaluate(child, facts, period=period).result != SATISFIED:
                    return None
                continue
            got = _and_leaves(child, facts, period=period)
            if got is None:
                return None
            leaves.extend(got)
        return leaves
    if op in ("or", "not"):
        return None
    return [node]


def _direction_of(comparator: str) -> str | None:
    if comparator in _LOWER_COMPARATORS:
        return "lower"
    if comparator in _UPPER_COMPARATORS:
        return "upper"
    return None


def _is_adjacent_tier(
    candidate: list[dict], reference: list[dict], *, period: tuple[date, date]
) -> bool:
    """两支是否同一指标上「上下界相接」的相邻两档：方向相反、边界值相同、期间相同。

    只要求方向相反不够：「收入 ≤1 亿且比例 ≥5%」与「收入 ≥5,000 万且比例 ≥4%」是
    两个区间重叠的并列选项，不是分档表——5,000 万到 1 亿之间本来就该按并列的「或」
    判成立。真正的分档表在交界处只有一个点，所以边界值必须相等。
    """

    for leaf in candidate:
        if leaf.get("op") != "compare":
            continue
        direction = _direction_of(str(leaf.get("comparator")))
        value = _to_decimal(leaf.get("value"))
        if direction is None or value is None:
            continue
        for other in reference:
            if other.get("op") != "compare":
                continue
            if str(other.get("factKey")) != str(leaf.get("factKey")):
                continue
            other_direction = _direction_of(str(other.get("comparator")))
            if other_direction is None or other_direction == direction:
                continue
            if _node_period(other, period) != _node_period(leaf, period):
                continue
            other_value = _to_decimal(other.get("value"))
            if other_value is not None and other_value == value:
                return True
    return False


def _split_keys(branches: list[list[dict]]) -> set[str]:
    """被两侧夹住的指标——即分档键（``revenue`` 既有 ``lte`` 又有 ``gte``）。"""
    sides: dict[str, set[str]] = {}
    for leaves in branches:
        for leaf in leaves:
            if leaf.get("op") != "compare":
                continue
            direction = _direction_of(str(leaf.get("comparator")))
            if direction is not None:
                sides.setdefault(str(leaf.get("factKey")), set()).add(direction)
    return {key for key, seen in sides.items() if len(seen) > 1}


def _unmet_stricter(
    candidate: list[dict],
    reference: list[dict],
    facts: FactTable,
    *,
    period: tuple[date, date],
    split_keys: set[str],
) -> bool:
    """候选支是否「区间内、要求更严却不成立」。"""
    for leaf in candidate:
        if leaf.get("op") != "compare":
            return False
        outcome = _evaluate(leaf, facts, period=period)
        if outcome.result == INSUFFICIENT:
            return False
        if outcome.result == SATISFIED:
            continue
        if str(leaf.get("factKey")) in split_keys:
            # 分档键不成立：企业在另一段区间，不是「更严的要求没达到」。
            return False
        counterpart = _counterpart(leaf, reference, period)
        if counterpart is None or not _stricter(leaf, counterpart):
            return False
    return True


def _counterpart(leaf: dict, reference: list[dict], period: tuple[date, date]) -> dict | None:
    direction = _direction_of(str(leaf.get("comparator")))
    span = _node_period(leaf, period)
    for other in reference:
        if other.get("op") != "compare":
            continue
        if str(other.get("factKey")) != str(leaf.get("factKey")):
            continue
        if _direction_of(str(other.get("comparator"))) != direction:
            continue
        if _node_period(other, period) != span:
            continue
        return other
    return None


def _stricter(first: dict, second: dict) -> bool:
    """同一指标、同一方向上，``first`` 的界是否严格严于 ``second``。"""
    direction = _direction_of(str(first.get("comparator")))
    if direction is None or direction != _direction_of(str(second.get("comparator"))):
        return False
    left, right = _to_decimal(first.get("value")), _to_decimal(second.get("value"))
    if left is None or right is None:
        return False
    if left != right:
        return left > right if direction == "lower" else left < right
    first_strict = str(first.get("comparator")) in ("gt", "lt")
    second_strict = str(second.get("comparator")) in ("gt", "lt")
    return first_strict and not second_strict


def _evaluate_compare(node: dict, facts: FactTable, *, period: tuple[date, date]) -> Evaluation:
    key = str(node.get("factKey"))
    span = _node_period(node, period)
    if span is None:
        return Evaluation(CONFLICT, "条件缺少可用的期间。", [], [])
    fact = facts.get(key, *span)
    ref = (key, span[0], span[1])
    if fact is None or not fact.known:
        return Evaluation(
            INSUFFICIENT,
            f"缺少事实 {key}（{span[0].isoformat()} 至 {span[1].isoformat()}），无法判断。",
            [ref],
            [ref],
        )

    comparator = str(node.get("comparator"))
    unit = FACT_UNITS.get(key)
    if unit in ("CNY", "person", "ratio"):
        left = fact.value if isinstance(fact.value, Decimal) else _to_decimal(fact.value)
        right = _to_decimal(node.get("value"))
        if left is None or right is None:
            return Evaluation(CONFLICT, f"事实 {key} 的取值无法用十进制比较。", [ref], [])
        ok = _compare_numbers(left, right, comparator)
        reason = (
            f"{key}={_fmt(left)}{_unit_label(unit)} "
            f"{_comparator_text(comparator)} {_fmt(right)}{_unit_label(unit)}"
            f"{'成立' if ok else '不成立'}。"
        )
        return Evaluation(
            SATISFIED if ok else NOT_SATISFIED, reason, [ref], [],
            {"factRef": _ref_json(ref), "value": _fmt(left)},
        )

    if unit == "code":
        ok = _compare_scalar(str(fact.value), str(node.get("value")), comparator)
        reason = f"{key}={fact.value} {'满足' if ok else '不满足'} {node.get('value')}。"
        return Evaluation(SATISFIED if ok else NOT_SATISFIED, reason, [ref], [])

    if unit == "boolean":
        ok = _compare_scalar(bool(fact.value), bool(node.get("value")), comparator)
        reason = f"{key}={fact.value} {'满足' if ok else '不满足'} {node.get('value')}。"
        return Evaluation(SATISFIED if ok else NOT_SATISFIED, reason, [ref], [])

    return Evaluation(CONFLICT, f"事实 {key} 的单位无法比较。", [ref], [])


#: 日期类事实的补问/理由文案用的中文名。
_DATE_LABELS = {"establishedDate": "成立日期", "specificMarketSince": "细分市场起始日期"}


def _evaluate_date(node: dict, facts: FactTable, *, period: tuple[date, date]) -> Evaluation:
    key = str(node.get("factKey"))
    label = _DATE_LABELS.get(key, key)
    span = _node_period(node, period)
    if span is None:
        return Evaluation(CONFLICT, "条件缺少可用的期间。", [], [])
    ref = (key, span[0], span[1])
    fact = facts.get(key, *span)
    if fact is None or not fact.known:
        return Evaluation(
            INSUFFICIENT,
            f"缺少{label}，无法判断时间条件。",
            [ref],
            [ref],
        )
    left = fact.value if isinstance(fact.value, date) else _as_date(str(fact.value))
    right = _as_date(node.get("value"))
    if left is None or right is None:
        return Evaluation(CONFLICT, "日期取值无法解析。", [ref], [])
    comparator = str(node.get("comparator"))
    ok = _compare_scalar(left.isoformat(), right.isoformat(), comparator)
    reason = f"{label} {left.isoformat()} {'满足' if ok else '不满足'} {comparator} {right.isoformat()}。"
    return Evaluation(SATISFIED if ok else NOT_SATISFIED, reason, [ref], [])


def _evaluate_industry_exclusion(
    node: dict, facts: FactTable, *, period: tuple[date, date]
) -> Evaluation:
    span = _node_period(node, period)
    if span is None:
        return Evaluation(CONFLICT, "条件缺少可用的期间。", [], [])
    ref = ("industry", span[0], span[1])
    fact = facts.get("industry", *span)
    if fact is None or not fact.known:
        return Evaluation(INSUFFICIENT, "缺少行业信息，无法判断是否属于排除行业。", [ref], [ref])
    excluded = [str(item) for item in node.get("excluded") or []]
    value = str(fact.value)
    if not value.strip():
        return Evaluation(INSUFFICIENT, "行业值为空，无法判断是否属于排除行业。", [ref], [ref])
    # 清单按**大类**粒度写（如「C16」），企业行业可能记到中类/小类（如「C1621」）。
    # 精确相等会让粗粒度清单对填得细的企业完全失效，把本该排除的企业判成「不排除」——
    # 是 fail-wrong 的方向，所以按前缀命中。
    hit = next((code for code in excluded if code and value.startswith(code)), None)
    if hit is not None:
        return Evaluation(
            NOT_SATISFIED,
            f"行业 {value} 属于排除清单（命中 {hit}），不满足该条款。",
            [ref],
            [],
        )
    # 反向：清单写的是企业行业**更细**的下级码（企业「C16」、清单「C1621」）。企业可能正
    # 落在那个被排除的小类里，也可能不在，手上的事实不足以判断——只能报证据不足。
    # 早先这里直接落到下面的「不在排除清单内」，等于把「不知道」写成「确认不排除」，又
    # 是一次 fail-wrong（M2 在 PR #12 指出）：企业行业只填到大类时，排除清单会静默失效。
    finer = next(
        (code for code in excluded if code and code != value and code.startswith(value)),
        None,
    )
    if finer is not None:
        return Evaluation(
            INSUFFICIENT,
            f"行业只记到 {value}，排除清单写的是更细的 {finer}，无法判断是否属于该类别，"
            f"请把企业行业补到小类，或转人工核查。",
            [ref],
            [ref],
        )
    return Evaluation(SATISFIED, f"行业 {value} 不在排除清单内。", [ref], [])


def _evaluate_quarterly_average(
    node: dict, facts: FactTable, *, period: tuple[date, date]
) -> Evaluation:
    metric = str(node.get("metric"))
    if metric not in QUARTERLY_METRICS:
        return Evaluation(CONFLICT, "季度平均指标不在枚举内。", [], [])
    start_key, end_key, unit = QUARTERLY_METRICS[metric]

    year = _natural_year_of(node, period)
    if year is None:
        return Evaluation(
            INSUFFICIENT,
            "季度平均要求完整自然年度的期间，当前期间不满足。",
            [],
            [],
        )

    refs: list[tuple[str, date, date]] = []
    missing: list[tuple[str, date, date]] = []
    inputs: list[dict[str, Any]] = []
    mids: list[Decimal] = []
    for quarter_start, quarter_end in quarters_of(year):
        start_fact = facts.get(start_key, quarter_start, quarter_end)
        end_fact = facts.get(end_key, quarter_start, quarter_end)
        start_value = _numeric_or_none(start_fact)
        end_value = _numeric_or_none(end_fact)
        start_ref = (start_key, quarter_start, quarter_end)
        end_ref = (end_key, quarter_start, quarter_end)
        refs.extend([start_ref, end_ref])
        if start_value is None:
            missing.append(start_ref)
        if end_value is None:
            missing.append(end_ref)
        if start_value is None or end_value is None:
            continue
        # 口径来自实现约定 2.2：每个季度先取 (期初+期末)/2，再对四个季度取平均。
        midpoint = ((start_value + end_value) / Decimal(2)).quantize(Decimal("0.000001"))
        mids.append(midpoint)
        inputs.append(
            {
                "quarter": f"{quarter_start.isoformat()}/{quarter_end.isoformat()}",
                "start": _fmt(start_value),
                "end": _fmt(end_value),
                "midpoint": _fmt(midpoint),
            }
        )

    if missing or len(mids) != 4:
        return Evaluation(
            INSUFFICIENT,
            f"季度平均需要 {year} 年 4 个季度的期初与期末共 8 个事实，仍缺 {len(missing)} 个。",
            refs,
            missing,
        )

    average = (sum(mids) / Decimal(len(mids))).quantize(Decimal("0.000001"))
    right = _to_decimal(node.get("value"))
    if right is None:
        return Evaluation(CONFLICT, "季度平均的比较值无法解析。", refs, [])
    comparator = str(node.get("comparator"))
    ok = _compare_numbers(average, right, comparator)
    reason = (
        f"{year} 年季度平均 {_fmt(average)}{_unit_label(unit)} "
        f"{_comparator_text(comparator)} {_fmt(right)}{_unit_label(unit)}"
        f"{'成立' if ok else '不成立'}。"
    )
    return Evaluation(
        SATISFIED if ok else NOT_SATISFIED,
        reason,
        refs,
        [],
        {
            "metric": metric,
            "inputs": inputs,
            "average": _fmt(average),
            "threshold": _fmt(right),
            "comparator": comparator,
        },
    )


def aggregate(results: Iterable[Evaluation]) -> str:
    """把多条条件的结果合并成政策级四态（实现约定 2.4）。

    优先级：``conflict``（条款冲突需人工复核）> ``not_satisfied``（硬性条件已不成立）
    > ``insufficient_evidence``（还缺事实）> ``satisfied``。
    """

    seen = {item.result for item in results}
    if CONFLICT in seen:
        return CONFLICT
    if NOT_SATISFIED in seen:
        return NOT_SATISFIED
    if INSUFFICIENT in seen:
        return INSUFFICIENT
    return SATISFIED


# --------------------------------------------------------------- 政策级求值


@dataclass(frozen=True, slots=True)
class CriterionRule:
    """参与求值的一条已审核条件；``review_finding=conflict`` 时固定返回冲突。"""

    id: Any
    title: str
    expression: Mapping[str, Any]
    review_finding: str = "none"


POLICY_UNSATISFIABLE = "POLICY_UNSATISFIABLE"

#: 会挡住发布（API-07）的政策级 finding。抽取阶段的 ``EXTRACTION_*`` 是过程提示
#: （``status=needs_review``），人工补录条款后本就消失，因此不在其列。
POLICY_BLOCKING_CODES = frozenset({POLICY_UNSATISFIABLE})


@dataclass(frozen=True, slots=True)
class PolicyContradiction:
    """两条条款合起来永远不成立——政策对任何企业都只能是 ``not_satisfied``。"""

    code: str
    message: str
    criterion_ids: tuple[Any, ...]


def policy_contradictions(criteria: Iterable[CriterionRule]) -> list[PolicyContradiction]:
    """找出「合取为空」的条款对（跨条款，单条 AST 校验看不出来）。

    政策级一律按 AND 合并（见 :func:`aggregate`），所以两条顶层原子条件若在同一
    事实、同一期间上要求互斥的取值，这条政策对任何企业都不可能是 ``satisfied``：
    管理员看到的是「不达标」，实际原因是标注把原文的「或」写成了两条并列的「且」。
    M3 的 SRDI 曾把「营收≥1000 万」与「营收<1000 万」并列，正是这一类。

    只看顶层 ``compare`` 节点。``or`` / ``not`` / ``quarterly_average`` 等节点内部
    的限制不在此列——OR 分支本来就允许互斥，报出来只会是误报。期间只在写法完全
    相同时合并（同为 ``assessment``，或相同的显式起止日期）：``assessment`` 展开成
    哪一段要等运行时才知道，草稿阶段不能拿它去和写死的日期比。

    单位不一致、取值不是合法十进制、比较符不在枚举内的组合一律跳过，交给单条校验
    去报，这里不重复报错也不猜。
    """

    groups: dict[tuple[str, Any], list[tuple[CriterionRule, Mapping[str, Any]]]] = {}
    for rule in criteria:
        node = rule.expression
        if not isinstance(node, Mapping) or node.get("op") != "compare":
            continue
        key = node.get("factKey")
        period = _period_identity(node.get("period"))
        if not isinstance(key, str) or key not in FACT_UNITS or period is None:
            continue
        groups.setdefault((key, period), []).append((rule, node))

    contradictions: list[PolicyContradiction] = []
    for (key, _period), members in groups.items():
        for left_index, (left_rule, left) in enumerate(members):
            for right_rule, right in members[left_index + 1 :]:
                if left_rule.id == right_rule.id:
                    continue
                reason = _disjoint_reason(left, right)
                if reason is None:
                    continue
                contradictions.append(
                    PolicyContradiction(
                        code=POLICY_UNSATISFIABLE,
                        message=(
                            f"条款「{left_rule.title}」（{left_rule.id}）与「{right_rule.title}」"
                            f"（{right_rule.id}）对同一事实 {key}、同一期间的要求互斥（{reason}），"
                            "政策级按「且」合并后永远无法满足。"
                            "若原文是「或」，请把两个分支写进同一条条件的 or 节点。"
                        ),
                        criterion_ids=(left_rule.id, right_rule.id),
                    )
                )
    return contradictions


def _period_identity(raw: Any) -> Any:
    """期间的可比标识；``None`` 表示这条条件不参与跨条款比较（写法不完整）。"""

    if raw == "assessment":
        return "assessment"
    if isinstance(raw, Mapping):
        start, end = raw.get("startDate"), raw.get("endDate")
        if isinstance(start, str) and isinstance(end, str):
            return (start, end)
    return None


def _disjoint_reason(left: Mapping[str, Any], right: Mapping[str, Any]) -> str | None:
    """两条同事实、同期间、同单位的 ``compare`` 是否互斥；互斥时返回人类可读的说明。"""

    if left.get("unit") != right.get("unit"):
        return None
    left_op, right_op = left.get("comparator"), right.get("comparator")
    if left_op not in COMPARATORS or right_op not in COMPARATORS:
        return None
    left_value, right_value = left.get("value"), right.get("value")

    if left.get("unit") in ("CNY", "person", "ratio"):
        left_number, right_number = _decimal_of(left_value), _decimal_of(right_value)
        if left_number is None or right_number is None:
            return None
        return _numeric_disjoint(left_op, left_number, right_op, right_number)

    # code / boolean：只有 eq 与 ne，互斥只可能是「同一个取值又要又不要」或「两个不同的等值」。
    if left_op == "eq" and right_op == "eq" and left_value != right_value:
        return f"eq {left_value} 与 eq {right_value}"
    if {left_op, right_op} == {"eq", "ne"}:
        equal_value = left_value if left_op == "eq" else right_value
        unequal_value = right_value if left_op == "eq" else left_value
        if equal_value == unequal_value:
            return f"eq {equal_value} 与 ne {unequal_value}"
    return None


def _decimal_of(value: Any) -> Decimal | None:
    if not isinstance(value, str) or not _DECIMAL_RE.match(value):
        return None
    try:
        return Decimal(value)
    except InvalidOperation:  # pragma: no cover - 正则已排除
        return None


def _numeric_bounds(
    comparator: str, value: Decimal
) -> tuple[Decimal | None, bool, Decimal | None, bool] | None:
    """把比较符化成区间 ``(下界, 下界是否可取, 上界, 上界是否可取)``；``ne`` 不是区间。"""

    if comparator == "gt":
        return value, False, None, False
    if comparator == "gte":
        return value, True, None, False
    if comparator == "lt":
        return None, False, value, False
    if comparator == "lte":
        return None, False, value, True
    if comparator == "eq":
        return value, True, value, True
    return None


def _numeric_disjoint(
    left_op: str, left_value: Decimal, right_op: str, right_value: Decimal
) -> str | None:
    left_bounds = _numeric_bounds(left_op, left_value)
    right_bounds = _numeric_bounds(right_op, right_value)
    if left_bounds is None or right_bounds is None:
        # 至少一侧是 ne：区间不是单段，只有另一侧把取值钉死在同一数值时才互斥。
        point = left_bounds if left_bounds is not None else right_bounds
        unequal = right_value if left_bounds is not None else left_value
        if point is not None and point[0] == unequal == point[2]:
            other_op = left_op if left_bounds is not None else right_op
            return f"{other_op} {point[0]} 与 ne {unequal}"
        return None

    low, low_inclusive = _tighter_low(left_bounds, right_bounds)
    high, high_inclusive = _tighter_high(left_bounds, right_bounds)
    if low is None or high is None:
        return None
    if low > high or (low == high and not (low_inclusive and high_inclusive)):
        return f"{left_op} {left_value} 与 {right_op} {right_value}"
    return None


def _tighter_low(
    left: tuple[Decimal | None, bool, Decimal | None, bool],
    right: tuple[Decimal | None, bool, Decimal | None, bool],
) -> tuple[Decimal | None, bool]:
    low, low_inclusive = left[0], left[1]
    if right[0] is None:
        return low, low_inclusive
    if low is None or right[0] > low:
        return right[0], right[1]
    if right[0] == low:
        return low, low_inclusive and right[1]
    return low, low_inclusive


def _tighter_high(
    left: tuple[Decimal | None, bool, Decimal | None, bool],
    right: tuple[Decimal | None, bool, Decimal | None, bool],
) -> tuple[Decimal | None, bool]:
    high, high_inclusive = left[2], left[3]
    if right[2] is None:
        return high, high_inclusive
    if high is None or right[2] < high:
        return right[2], right[3]
    if right[2] == high:
        return high, high_inclusive and right[3]
    return high, high_inclusive


@dataclass(slots=True)
class CriterionEvaluation:
    criterion_id: Any
    result: str
    reason: str
    fact_refs: list[tuple[str, date, date]]
    missing: list[tuple[str, date, date]]
    calculation: dict[str, Any] | None = None


@dataclass(slots=True)
class PolicyEvaluation:
    policy_id: Any
    version: str
    result: str
    criteria: list[CriterionEvaluation]
    dependencies: list[tuple[str, date, date]]


@dataclass(frozen=True, slots=True)
class OutcomeEvaluation:
    outcome_id: Any
    status: str
    reason: str
    criterion_ids: tuple[Any, ...]


def _group_status(results: Sequence[str], mode: str) -> str:
    """all / any / none 三种条件组合的四态真值（强 Kleene 口径）。"""

    if mode == "all":
        if CONFLICT in results:
            return CONFLICT
        if NOT_SATISFIED in results:
            return NOT_SATISFIED
        if INSUFFICIENT in results:
            return INSUFFICIENT
        return SATISFIED
    if mode == "any":
        # 与政策级四态一致：冲突优先，不能因为另一分支满足就掩盖需复核的分支。
        if CONFLICT in results:
            return CONFLICT
        if SATISFIED in results:
            return SATISFIED
        if INSUFFICIENT in results:
            return INSUFFICIENT
        return NOT_SATISFIED
    # none：所有引用条件都不能成立
    if CONFLICT in results:
        return CONFLICT
    if SATISFIED in results:
        return NOT_SATISFIED
    if INSUFFICIENT in results:
        return INSUFFICIENT
    return SATISFIED


#: 出口结果 → 对外状态（与 issue #99 的 matched/not_matched/... 对齐）。
_OUTCOME_STATUS = {
    SATISFIED: "matched",
    NOT_SATISFIED: "not_matched",
    INSUFFICIENT: "insufficient_evidence",
    CONFLICT: "conflict",
}


def evaluate_outcome(
    *,
    outcome_id: Any,
    when: Mapping[str, Sequence[Any]],
    criterion_results: Sequence[CriterionEvaluation],
) -> OutcomeEvaluation:
    """按出口自己的条件组合求值，不改变政策整体四态。"""

    by_id = {item.criterion_id: item.result for item in criterion_results}
    referenced: list[Any] = []
    group_results: list[str] = []
    for mode in ("all", "any", "none"):
        ids = list(when.get(mode) or [])
        referenced.extend(ids)
        results = [by_id.get(item, INSUFFICIENT) for item in ids]
        if results:
            group_results.append(_group_status(results, mode))
    if not group_results:
        status = "insufficient_evidence"
        reason = "该待遇没有绑定可核对的条款。"
    else:
        if CONFLICT in group_results:
            result = CONFLICT
            reason = "待遇对应的条款存在冲突或引用失效，需人工复核。"
        elif NOT_SATISFIED in group_results:
            result = NOT_SATISFIED
            reason = "部分待遇条件未满足。"
        elif INSUFFICIENT in group_results:
            result = INSUFFICIENT
            reason = "待遇条件所需的信息还不完整。"
        else:
            result = SATISFIED
            reason = "待遇对应的条件已初步满足，是否享受以申报审核结果为准。"
        status = _OUTCOME_STATUS[result]
    return OutcomeEvaluation(
        outcome_id=outcome_id,
        status=status,
        reason=reason,
        criterion_ids=tuple(dict.fromkeys(referenced)),
    )


def evaluate_policy(
    *,
    policy_id: Any,
    version: str,
    criteria: Iterable[CriterionRule],
    facts: FactTable,
    period: tuple[date, date],
    as_of: date | None = None,
) -> PolicyEvaluation:
    """按政策快照求四态。``as_of`` 仅用于审计与时间门槛判断，不改变规则口径。

    政策级默认 AND：存在冲突为 ``conflict``；否则任一条件不满足为
    ``not_satisfied``；否则存在必要事实未知为 ``insufficient_evidence``；全部满足
    才是 ``satisfied``。
    """

    evaluations: list[CriterionEvaluation] = []
    for rule in criteria:
        if rule.review_finding == "conflict":
            evaluations.append(
                CriterionEvaluation(
                    criterion_id=rule.id,
                    result=CONFLICT,
                    reason="该条款在来源中互相抵触，需人工复核后才能给出肯定结论。",
                    fact_refs=[],
                    missing=[],
                )
            )
            continue
        outcome = evaluate_expression(rule.expression, facts, period=period)
        evaluations.append(
            CriterionEvaluation(
                criterion_id=rule.id,
                result=outcome.result,
                reason=outcome.reason,
                fact_refs=outcome.fact_refs,
                missing=outcome.missing,
                calculation=outcome.calculation,
            )
        )

    dependencies: list[tuple[str, date, date]] = []
    for item in evaluations:
        for ref in item.fact_refs:
            if ref not in dependencies:
                dependencies.append(ref)

    return PolicyEvaluation(
        policy_id=policy_id,
        version=version,
        result=aggregate(
            Evaluation(item.result, item.reason, item.fact_refs, item.missing)
            for item in evaluations
        ),
        criteria=evaluations,
        dependencies=dependencies,
    )


# --------------------------------------------------------------------- 工具


def quarters_of(year: int) -> list[tuple[date, date]]:
    bounds = ((1, 3), (4, 6), (7, 9), (10, 12))
    return [(date(year, start, 1), date(year, end, calendar.monthrange(year, end)[1])) for start, end in bounds]


def _node_period(node: dict, period: tuple[date, date]) -> tuple[date, date] | None:
    raw = node.get("period")
    if raw == "assessment":
        return period
    start = _as_date((raw or {}).get("startDate")) if isinstance(raw, dict) else None
    end = _as_date((raw or {}).get("endDate")) if isinstance(raw, dict) else None
    if start is None or end is None:
        return None
    return start, end


def _natural_year_of(node: dict, period: tuple[date, date]) -> int | None:
    span = _node_period(node, period)
    if span is None or not _is_full_natural_year(*span):
        return None
    return span[0].year


def _is_full_natural_year(start: date, end: date) -> bool:
    return (
        start.month == 1
        and start.day == 1
        and end.month == 12
        and end.day == 31
        and start.year == end.year
    )


def _compare_numbers(left: Decimal, right: Decimal, comparator: str) -> bool:
    if comparator == "lt":
        return left < right
    if comparator == "lte":
        return left <= right
    if comparator == "eq":
        return left == right
    if comparator == "gte":
        return left >= right
    if comparator == "gt":
        return left > right
    if comparator == "ne":
        return left != right
    raise ValueError(f"未知比较符 {comparator}")


def _compare_scalar(left: Any, right: Any, comparator: str) -> bool:
    if comparator == "eq":
        return left == right
    if comparator == "ne":
        return left != right
    if comparator == "lt":
        return left < right
    if comparator == "lte":
        return left <= right
    if comparator == "gt":
        return left > right
    if comparator == "gte":
        return left >= right
    raise ValueError(f"未知比较符 {comparator}")


def _comparator_text(comparator: str) -> str:
    return {
        "lt": "<",
        "lte": "≤",
        "eq": "=",
        "gte": "≥",
        "gt": ">",
        "ne": "≠",
    }.get(comparator, comparator)


def _unit_label(unit: str | None) -> str:
    return {"CNY": " 元", "person": " 人"}.get(unit or "", "")


def _fmt(value: Decimal) -> str:
    text = format(value.normalize(), "f")
    return text


def _numeric_or_none(fact: FactSnapshot | None) -> Decimal | None:
    if fact is None or not fact.known:
        return None
    return fact.value if isinstance(fact.value, Decimal) else _to_decimal(fact.value)


def _to_decimal(value: Any) -> Decimal | None:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool) or value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _as_date(value: Any) -> date | None:
    if isinstance(value, date) and not hasattr(value, "hour"):
        return value
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _merge(groups: Iterable[list[tuple[str, date, date]]]) -> list[tuple[str, date, date]]:
    out: list[tuple[str, date, date]] = []
    for group in groups:
        for ref in group:
            if ref not in out:
                out.append(ref)
    return out


def _ref_json(ref: tuple[str, date, date]) -> dict[str, str]:
    return {"key": ref[0], "period": {"startDate": ref[1].isoformat(), "endDate": ref[2].isoformat()}}


def _join(path: str, *parts: str | int) -> str:
    return "/".join([path, *[str(part) for part in parts]]) if path else "/".join(str(part) for part in parts)
