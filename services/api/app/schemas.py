"""Request/response models for the implemented subset of the HTTP contract.

Field names follow ``contracts/openapi.yaml`` (camelCase on the wire). These are
wire models only: business rules (URL allow-listing, date ordering, file
content) live in ``agents/ingestion.py`` and the routes.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
)
from pydantic.alias_generators import to_camel

from .auth import (
    MAX_USERNAME_LENGTH,
    MIN_USERNAME_LENGTH,
    USERNAME_PATTERN,
    USERNAME_RULE_MESSAGE,
    normalize_username,
    username_is_valid,
)

NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
Sha256Hex = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]

PolicyType = Literal["tax", "grant"]
DraftStatus = Literal["pending_parse", "pending_review", "published", "closed"]
SourceKind = Literal["body", "attachment"]
ReviewFinding = Literal["none", "conflict"]
ValidationStatus = Literal["pending", "passed", "failed"]
AgentStage = Literal[
    "ingestion",
    "extraction",
    "citation_validation",
    "human_review",
    "profile",
    "retrieval",
    "evaluation",
    "questioning",
    "explanation",
]
AgentStatus = Literal["ok", "needs_review", "retryable_error", "fatal_error"]


class WireModel(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        populate_by_name=True,
        alias_generator=to_camel,
        str_strip_whitespace=False,
    )


class Period(WireModel):
    start_date: date
    end_date: date


class ApplicationWindow(WireModel):
    # 契约的 Timestamp 是 RFC 3339 date-time，必须带时区；无时区输入在入口就拒绝，
    # 否则与库里的 aware 值比较会抛 TypeError 变成 500。
    opens_at: AwareDatetime
    closes_at: AwareDatetime


class PolicyImportMetadata(WireModel):
    policy_id: UUID | None = None
    version: NonEmptyStr
    title: NonEmptyStr
    policy_type: PolicyType = Field(alias="type")
    issuer: NonEmptyStr
    region: NonEmptyStr
    document_number: str | None
    applicable_entities: list[NonEmptyStr] = Field(min_length=1)
    published_at: date
    effective_from: date
    effective_to: date | None
    application_window: ApplicationWindow | None
    source_url: str
    official_entry_url: str


class SourceSpan(WireModel):
    source_id: UUID
    source_url: str
    source_version: NonEmptyStr
    page: Annotated[int, Field(ge=1)] | None
    section: NonEmptyStr | None
    quote: NonEmptyStr
    text_hash: Sha256Hex


class SourceDocument(WireModel):
    id: UUID
    kind: SourceKind
    source_url: str
    title: str
    fetched_at: datetime
    content_hash: Sha256Hex
    text: str


class Criterion(WireModel):
    id: UUID
    title: NonEmptyStr
    expression: dict[str, Any]
    source_spans: list[SourceSpan]
    review_finding: ReviewFinding
    validation_status: ValidationStatus


OutcomeType = Literal["tax_benefit", "funding", "other"]


class OutcomeWhen(WireModel):
    """待遇出口的条件组合；引用同一政策版本的 criterionId。"""

    all: list[UUID]
    any: list[UUID]
    none: list[UUID]


OutcomeRelationship = Literal["unspecified", "exclusive", "stackable"]


class OutcomeDraft(WireModel):
    outcome_id: UUID
    title: NonEmptyStr
    description: NonEmptyStr
    outcome_type: OutcomeType
    when: OutcomeWhen
    source_spans: list[SourceSpan] = Field(min_length=1)
    review_finding: ReviewFinding
    relationship: OutcomeRelationship = "unspecified"
    mutex_group: NonEmptyStr | None = None
    #: 政策原文写明的标准金额/上限（人民币十进制字符串）；不是企业实际可得金额。
    benefit_amount: NonEmptyStr | None = None
    #: 比例（0–1），按 benefit_base 事实测算；仅用于展示，不承诺到账。
    benefit_ratio: NonEmptyStr | None = None
    benefit_base: NonEmptyStr | None = None
    benefit_cap: NonEmptyStr | None = None
    benefit_note: NonEmptyStr | None = None


class PolicyOutcome(OutcomeDraft):
    validation_status: ValidationStatus


class ValidationFinding(WireModel):
    criterion_id: UUID | None
    code: str
    message: str
    source_spans: list[SourceSpan]


class PolicyDraft(WireModel):
    id: UUID
    version: str
    title: NonEmptyStr
    policy_type: PolicyType = Field(alias="type")
    issuer: NonEmptyStr
    region: NonEmptyStr
    document_number: str | None
    applicable_entities: list[NonEmptyStr]
    published_at: date
    effective_from: date
    effective_to: date | None
    application_window: ApplicationWindow | None
    source_url: str
    official_entry_url: str
    status: DraftStatus
    revision: UUID
    sources: list[SourceDocument]
    criteria: list[Criterion]
    outcomes: list[PolicyOutcome] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    validation_findings: list[ValidationFinding]
    #: 旁表没有记录时省略该字段；有记录才带上（见 DateProvenance）。
    date_provenance: DateProvenance | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class PolicyDraftList(WireModel):
    items: list[PolicyDraft]
    next_cursor: str | None


class CriterionDraft(WireModel):
    """API-06 请求里的条款草稿；``validationStatus`` 只由服务端计算。"""

    id: UUID
    title: NonEmptyStr
    expression: dict[str, Any]
    source_spans: list[SourceSpan] = Field(min_length=1)
    review_finding: ReviewFinding


class ModelUsage(WireModel):
    mode: Literal["deepseek", "fixture", "saved"]
    model_version: str | None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    elapsed_ms: int = Field(ge=0)
    # rc.7：上游没回**完整可用**的用量时为真，这两个数值不得计入费用。
    # rc.7 自己产生的未知一律是 0/0；重放 rc.6 写下的记录时（rc.6 对两个计数各自
    # `or 0` 兜底，判不出缺哪一个）数值原样保留，可能是 ``120/0`` 这样的一半。
    # **已知时省略该字段**：契约是 ``additionalProperties: false``，按 rc.6 严格校验的
    # 旧消费者会把多出来的属性判为非法响应。省略后常路径（用量已知）的响应与 rc.6
    # 逐字段一致；只有「未知」这一异常才多一个字段，旧消费者会在那里**失败而不是**
    # 悄悄把占位 0 当真实用量——失败是这里想要的。
    tokens_unknown: bool = Field(default=False, exclude_if=lambda value: value is False)


class ExtractPolicyInput(WireModel):
    version: NonEmptyStr
    model_version: NonEmptyStr | None = None


class ExtractionResult(WireModel):
    draft: PolicyDraft
    criteria_drafts: list[Criterion]
    validation_findings: list[ValidationFinding]
    usage: ModelUsage


class SaveCriteriaInput(WireModel):
    version: NonEmptyStr
    criteria: list[CriterionDraft] = Field(min_length=1)
    #: 缺省（null）表示「本次不修改待遇」；显式空数组表示清空。
    outcomes: list[OutcomeDraft] | None = None


class SaveCriteriaResult(WireModel):
    draft: PolicyDraft
    criteria: list[Criterion]
    outcomes: list[PolicyOutcome] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    validation_findings: list[ValidationFinding]


class PublishPolicyInput(WireModel):
    version: NonEmptyStr
    review_confirmed: Literal[True]


class PreparationTemplateItem(WireModel):
    title: str
    description: str
    required_fact_refs: list[dict[str, Any]]


class PreparationTemplate(WireModel):
    policy_type: PolicyType = Field(alias="type")
    handling_mode: Literal["tax_self_assessment", "grant_application"]
    official_entry_url: str
    deadline: AwareDatetime | None
    items: list[PreparationTemplateItem]


class PolicyDetail(WireModel):
    id: UUID
    title: NonEmptyStr
    policy_type: PolicyType = Field(alias="type")
    issuer: NonEmptyStr
    region: NonEmptyStr
    version: str
    status: Literal["published", "closed"]
    effective_from: date
    effective_to: date | None
    application_window: ApplicationWindow | None
    source_url: str
    document_number: str | None
    applicable_entities: list[NonEmptyStr]
    published_at: date
    official_entry_url: str
    sources: list[SourceDocument] = Field(min_length=1)
    criteria: list[Criterion] = Field(min_length=1)
    outcomes: list[PolicyOutcome] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    preparation_template: PreparationTemplate
    date_provenance: DateProvenance | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


# ------------------------------------------------- 日期来源（B1b，E3 草案）
#
# D-1 的形状：``{version, effectiveFrom, effectiveTo, applicationWindow, note}``，
# 每个日期字段 ``{status, source, locator, note}``；``derived`` 另带 ``basis`` 与
# ``derivedFrom``。``source`` 只给 ``body``/``attachment``，不暴露内部来源行 id。
# 旁表没有记录时整个字段省略（旧消费者与 rc.1 响应逐字段一致）。

DateProvenanceStatus = Literal["verified", "derived", "unverified", "not_applicable", "unknown"]


class DateProvenanceField(WireModel):
    status: DateProvenanceStatus
    source: SourceKind | None = None
    locator: NonEmptyStr | None = None
    basis: NonEmptyStr | None = None
    derived_from: NonEmptyStr | None = None
    note: NonEmptyStr | None = None


class DateProvenance(WireModel):
    version: Annotated[int, Field(ge=1)]
    effective_from: DateProvenanceField | None = None
    effective_to: DateProvenanceField | None = None
    application_window: DateProvenanceField | None = None
    note: NonEmptyStr | None = None


class HealthResponse(WireModel):
    status: Literal["ok"]
    version: str


# ------------------------------------------------------- 企业画像（API-08/09/10）

FactKey = Literal[
    "region",
    "industry",
    "establishedDate",
    "taxableIncome",
    "rdExpense",
    "rdActivity",
    "employeeCountStart",
    "employeeCountEnd",
    "assetsStart",
    "assetsEnd",
    "revenue",
    "equityFinancing",
    "rdExpenseIncrease",
    "rdExpenseRevenueRatio",
    "rdAddDeductionClaimed",
    "creditRecord",
    "specificMarketSince",
    "independentLegalEntity",
]
FactUnit = Literal["code", "date", "CNY", "boolean", "person", "ratio"]
FactSource = Literal["user_input", "synthetic_material"]

#: 值只能是字符串、布尔或 null；数值一律用十进制字符串，避免浮点误差。
FactValue = str | bool | None


class FactRef(WireModel):
    key: FactKey
    period: Period


class FactInput(WireModel):
    key: FactKey
    value: FactValue
    unit: FactUnit
    period: Period
    source: FactSource


class EnterpriseFact(FactInput):
    verified: bool


class EnterpriseInput(WireModel):
    name_synthetic: str = Field(min_length=1, max_length=100)
    period: Period
    facts: list[FactInput] = Field(min_length=2)


# ------------------------------------------------------ 惠说惠做（#49 / E5）


AssistantKind = Literal["clarification", "reply", "profile_draft"]


class AssistantEvidence(WireModel):
    """一条建议值的依据：来自对话或上传的文件，原句必须能在来源里逐字找到。"""

    message_id: NonEmptyStr | None = None
    file_id: UUID | None = None
    page: int | None = Field(default=None, ge=1)
    quote: NonEmptyStr


class AssistantItem(WireModel):
    """草稿里的一项：字段、建议值、期间、原值与原句。"""

    key: FactKey
    #: 中文字段名由后端给（前端不再自建字典，见 #88 复审结论）。
    label: str
    value: FactValue
    unit: FactUnit
    unit_label: str
    period: Period
    #: 生成草稿时画像里的原值；只是快照，不作批量保存的版本校验依据。
    current_value: FactValue = None
    evidence: list[AssistantEvidence] = Field(min_length=1)


class AssistantUsage(WireModel):
    mode: Literal["fixture", "deepseek", "rule"]
    input_tokens: int = 0
    output_tokens: int = 0
    #: 上游没给用量时为真：此时两个计数只是占位，聚合时要与真实 0 分开。
    tokens_unknown: bool = False
    elapsed_ms: int = 0


class AssistantReply(WireModel):
    """一轮对话的结果：只追问 / 只回执 / 出草稿。"""

    kind: AssistantKind
    text: str
    questions: list[str] = Field(default_factory=list)
    items: list[AssistantItem] = Field(default_factory=list)
    #: 上下文装不下时置真，并在 text 里提示可能遗漏。
    truncated: bool = False
    usage: AssistantUsage | None = None


class AssistantSendRequest(WireModel):
    client_message_id: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    text: Annotated[str, StringConstraints(max_length=2000)] | None = None
    file_ids: list[UUID] = Field(default_factory=list, max_length=5)


class AssistantAttachment(WireModel):
    file_id: UUID
    name: str


class AssistantSessionMessage(WireModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    created_at: AwareDatetime
    attachments: list[AssistantAttachment] = Field(default_factory=list)


class AssistantSession(WireModel):
    messages: list[AssistantSessionMessage]


class AssistantFileInfo(WireModel):
    file_id: UUID
    name: str
    kind: Literal["text", "pdf", "image"]
    page_count: int
    char_count: int
    warnings: list[str] = Field(default_factory=list)


class FactBatchItem(WireModel):
    key: FactKey
    value: FactValue
    unit: FactUnit
    period: Period
    source: FactSource


class FactBatchRequest(WireModel):
    items: list[FactBatchItem] = Field(min_length=1, max_length=20)


class FactBatchApplied(WireModel):
    key: FactKey
    period: Period
    previous_value: FactValue = None


class FactBatchResult(WireModel):
    enterprise: Enterprise
    applied: list[FactBatchApplied]


class Enterprise(WireModel):
    id: UUID
    name_synthetic: str = Field(min_length=1, max_length=100)
    period: Period
    facts: list[EnterpriseFact]
    fact_version: Sha256Hex


class FactUpdate(WireModel):
    value: FactValue
    unit: FactUnit
    period: Period
    source: FactSource


# --------------------------------------------------------- 判断与结果（API-11/12）

AssessmentResult = Literal["satisfied", "not_satisfied", "insufficient_evidence", "conflict"]
Validity = Literal["current", "stale"]


class EvidenceRef(WireModel):
    policy_id: UUID
    source_id: UUID
    source_url: str
    source_version: NonEmptyStr
    page: Annotated[int, Field(ge=1)] | None
    section: NonEmptyStr | None
    quote: NonEmptyStr
    text_hash: Sha256Hex


class CalculationInput(WireModel):
    fact_ref: FactRef
    value: str | None


class Calculation(WireModel):
    formula: str
    inputs: list[CalculationInput]
    intermediate_values: list[str]
    value: str | None
    unit: FactUnit


class CriterionResult(WireModel):
    criterion_id: UUID
    result: AssessmentResult
    reason: NonEmptyStr
    fact_refs: list[FactRef]
    evidence_refs: list[EvidenceRef]
    calculation: Calculation | None


class NextQuestion(WireModel):
    fact_ref: FactRef
    prompt: NonEmptyStr
    reason: NonEmptyStr
    rank: Annotated[int, Field(ge=1)]


class StaleReason(WireModel):
    code: Literal[
        "policy_changed",
        "fact_changed",
        "window_closed",
        "policy_expired",
        "valid_until_passed",
    ]
    message: NonEmptyStr
    changed_criterion_ids: list[UUID]
    changed_fact_refs: list[FactRef]


#: 材料的四种状态，一律说「程序查到什么」，不说「材料有没有交」：
#: ``facts_filled`` = 这份材料要证明的事实都有取值（**不代表材料已提交或已核验**）；
#: ``facts_missing`` = 有事实键，但至少一个还没取值；
#: ``manual_check`` = 这份材料本来就不由程序判断（没有事实键），不能显示成资料缺失；
#: ``policy_closed`` = 政策已到期或申报窗口已关，材料再齐也没处交。
MaterialStatus = Literal["facts_filled", "facts_missing", "manual_check", "policy_closed"]


class PreparationItem(WireModel):
    material_id: NonEmptyStr
    title: NonEmptyStr
    description: str
    required_fact_refs: list[FactRef]
    missing: bool
    status: MaterialStatus


class Preparation(WireModel):
    policy_type: PolicyType = Field(alias="type")
    handling_mode: Literal["tax_self_assessment", "grant_application"]
    official_entry_url: str
    deadline: AwareDatetime | None
    items: list[PreparationItem]


OutcomeStatus = Literal["matched", "not_matched", "insufficient_evidence", "conflict"]


class OutcomeConditionResult(WireModel):
    criterion_id: UUID
    result: AssessmentResult


class OutcomeAssessment(WireModel):
    outcome_id: UUID
    title: NonEmptyStr
    description: NonEmptyStr
    outcome_type: OutcomeType
    status: OutcomeStatus
    relationship: OutcomeRelationship = "unspecified"
    note: NonEmptyStr | None = None
    conditions: list[OutcomeConditionResult]
    fact_refs: list[FactRef]
    missing: list[FactRef]
    evidence_refs: list[EvidenceRef]
    #: 政策原文写明的标准/上限，不是企业实际可得。
    policy_amount: NonEmptyStr | None = None
    #: 政策写明的上限；单独出现时也要返回。
    policy_cap: NonEmptyStr | None = None
    #: 按企业事实与政策比例算出的估算值；仅参考。
    estimated_amount: NonEmptyStr | None = None
    estimate_note: NonEmptyStr | None = None


class PolicyAssessment(WireModel):
    policy_id: UUID
    result: AssessmentResult
    validity: Validity
    stale_reasons: list[StaleReason]
    criteria_results: list[CriterionResult]
    missing_facts: list[FactRef]
    next_question: NextQuestion | None
    valid_until: AwareDatetime | None
    preparation: Preparation
    outcomes: list[OutcomeAssessment] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    benefit_summary: NonEmptyStr | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    explanation: NonEmptyStr
    explanation_mode: Literal["deepseek", "saved", "fixture"]
    warnings: list[str]


class AssessmentInput(WireModel):
    enterprise_id: UUID
    policy_ids: list[UUID] = Field(min_length=1, max_length=7)
    as_of: AwareDatetime
    period: Period
    supersedes_run_id: UUID | None = None
    skipped_fact_refs: list[FactRef] | None = None


class AssessmentRun(WireModel):
    id: UUID
    enterprise_id: UUID
    period: Period
    as_of: AwareDatetime
    created_at: AwareDatetime
    policy_version_map: dict[str, NonEmptyStr]
    fact_version: Sha256Hex
    rule_version: NonEmptyStr
    supersedes_run_id: UUID | None
    assessments: list[PolicyAssessment] = Field(min_length=1, max_length=7)


class PolicySummary(WireModel):
    id: UUID
    title: NonEmptyStr
    policy_type: PolicyType = Field(alias="type")
    issuer: NonEmptyStr
    region: NonEmptyStr
    version: str
    status: Literal["published", "closed"]
    effective_from: date
    effective_to: date | None
    application_window: ApplicationWindow | None
    source_url: str
    date_provenance: DateProvenance | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class PolicyList(WireModel):
    items: list[PolicySummary]
    next_cursor: str | None


# ------------------------------------------------------- D5 指标（E3 草案）

MetricState = Literal["precise", "partial", "not_collected"]


class MetricAvailability(WireModel):
    """单个指标的覆盖状态；``coverageFrom`` 是覆盖起点（部分覆盖时才有）。"""

    state: MetricState
    coverage_from: AwareDatetime | None = None
    reason: NonEmptyStr | None = None


class ReviewWorkloadDay(WireModel):
    date: date
    new_drafts: Annotated[int, Field(ge=0)]
    reviews_completed: Annotated[int, Field(ge=0)] | None
    pending_at_end_of_day: Annotated[int, Field(ge=0)] | None
    availability: dict[str, MetricAvailability]
    day_open: bool


class ReviewWorkloadResponse(WireModel):
    range_start: date = Field(alias="from")
    range_end: date = Field(alias="to")
    time_zone: Literal["Asia/Shanghai"]
    generated_at: AwareDatetime
    days: list[ReviewWorkloadDay]


class AssessmentRunsDay(WireModel):
    date: date
    total: Annotated[int, Field(ge=0)] | None
    succeeded: Annotated[int, Field(ge=0)] | None
    failed: Annotated[int, Field(ge=0)] | None
    unfinished: Annotated[int, Field(ge=0)] | None
    duration_sample_count: Annotated[int, Field(ge=0)]
    avg_duration_ms: Annotated[int, Field(ge=0)] | None
    availability: dict[str, MetricAvailability]
    day_open: bool


class AssessmentRunsResponse(WireModel):
    range_start: date = Field(alias="from")
    range_end: date = Field(alias="to")
    time_zone: Literal["Asia/Shanghai"]
    generated_at: AwareDatetime
    days: list[AssessmentRunsDay]


# --------------------------------------------------- D4 完整度（E3 草案）

CompletenessStatus = Literal[
    "filled",
    "filled_unverified",
    "answered_unknown",
    "not_answered",
    "not_applicable",
    "applicability_unknown",
    "not_due",
]


class CompletenessUnit(WireModel):
    fact_key: str
    period_start: date
    period_end: date
    group: Literal["basic", "operation", "rd", "credit", "other"]
    status: CompletenessStatus


class CompletenessGroup(WireModel):
    key: Literal["basic", "operation", "rd", "credit", "other"]
    label: NonEmptyStr
    applicable_count: Annotated[int, Field(ge=0)]
    filled_count: Annotated[int, Field(ge=0)]
    ratio: Annotated[float, Field(ge=0, le=1)] | None


class CompletenessManualReview(WireModel):
    policy_id: UUID
    policy_version: NonEmptyStr
    criterion_id: UUID | None
    title: NonEmptyStr
    reason: NonEmptyStr


class CompletenessTotals(WireModel):
    applicable_count: Annotated[int, Field(ge=0)]
    filled_count: Annotated[int, Field(ge=0)]
    ratio: Annotated[float, Field(ge=0, le=1)] | None
    answered_unknown_count: Annotated[int, Field(ge=0)]
    not_due_count: Annotated[int, Field(ge=0)]
    not_applicable_count: Annotated[int, Field(ge=0)]
    applicability_unknown_count: Annotated[int, Field(ge=0)]


class CompletenessScope(WireModel):
    mode: Literal["profile", "run", "explicit"]
    policy_versions: dict[str, NonEmptyStr]


class CompletenessResponse(WireModel):
    enterprise_id: UUID
    as_of: AwareDatetime
    scope: CompletenessScope
    definition_version: Literal["d4.static.v1"]
    applicability_mode: Literal["static"]
    units: list[CompletenessUnit]
    groups: list[CompletenessGroup]
    totals: CompletenessTotals
    manual_review: list[CompletenessManualReview]
    generated_at: AwareDatetime


# ------------------------------------------------------------------ API-13/14


class TraceObjectRef(WireModel):
    """轨迹步骤指向的内部对象；不是引文，可回溯原文见 ``CriterionResult.evidence_refs``。"""

    type: Literal["enterprise", "policy", "policyVersion"]
    id: UUID


class TraceStep(WireModel):
    """一条脱敏轨迹；只有 ``sequence/stage/status/summary`` 类字段，不含提示词或原始资料。"""

    sequence: Annotated[int, Field(ge=1)]
    stage: AgentStage
    status: AgentStatus
    input_summary: str
    output_summary: str
    object_refs: list[TraceObjectRef]
    policy_id: UUID | None
    policy_version: str | None
    model_or_rule_version: str
    elapsed_ms: Annotated[int, Field(ge=0)]
    error_code: str | None
    human_action: str | None


class TraceResponse(WireModel):
    steps: list[TraceStep]


# ------------------------------------------------------- 账号与会话（E1，AUTH）

UserRole = Literal["enterprise", "reviewer"]


class User(WireModel):
    """对外身份；不返回密码哈希、注册密钥或任何会话凭据。

    用户名带与注册同一组约束：库表 ``009`` 的 CHECK 保证只会有这个形状，这里把不变式
    也写进响应 schema，发布出去的文档才和 ``RegisterRequest`` 说同一件事。
    """

    id: UUID
    username: Annotated[
        str,
        StringConstraints(
            min_length=MIN_USERNAME_LENGTH,
            max_length=MAX_USERNAME_LENGTH,
            pattern=USERNAME_PATTERN.pattern,
        ),
    ]
    role: UserRole
    enterprise_id: UUID | None


class RegisterRequest(WireModel):
    """注册请求。

    用户名的规则只有一处真值：``app/auth.py`` 的 ``USERNAME_PATTERN``（3—32 位
    ``[a-z0-9_.-]``）。这里用它生成 JSON Schema，发布出去的 ``pattern``/``maxLength``
    与契约同源。M2 在 #61 复审指出：先前 schema 写到 64 位、规则却在 handler 里另判，
    按契约构造的 33—64 位用户名能过 schema 却被 422 拒绝——现在两者给同一个答案。

    口径（#61 复审 P2）：**契约约束的是请求体里的原始值**，调用方先 trim、转小写再发；
    服务端在校验前还做一次幂等的规范化，属于容错而不是契约承诺——按契约构造的合法值
    原样通过、原样入库，服务端不会静默改写它。
    """

    username: Annotated[
        str,
        StringConstraints(
            min_length=MIN_USERNAME_LENGTH,
            max_length=MAX_USERNAME_LENGTH,
            pattern=USERNAME_PATTERN.pattern,
        ),
    ]
    password: Annotated[str, StringConstraints(min_length=12, max_length=128)]
    enterprise: EnterpriseInput | None = None
    reviewer_signup_key: Annotated[str, StringConstraints(min_length=16)] | None = None

    @field_validator("username", mode="before")
    @classmethod
    def _normalize_username(cls, value: object) -> object:
        """服务端容错：先 trim + 小写再判规则；不合法就给一句能读懂的中文说明。

        契约要求调用方发送**已规范化**的值（``pattern``/``maxLength`` 就是按发送值写的），
        所以这里接受带首尾空白或大写的输入只是宽容处理，不是承诺：合法值本来就原样通过，
        不会被改写。非字符串原样放行，让类型校验按 ``type_error`` 处理（与其它字段同一个
        信封）。规范化本身交给 ``auth.normalize_username``，不在这里重写一遍。
        """

        if not isinstance(value, str):
            return value
        username = normalize_username(value)
        if not username_is_valid(username):
            raise ValueError(USERNAME_RULE_MESSAGE)
        return username


class RegisterResponse(WireModel):
    user: User


class LoginRequest(WireModel):
    username: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class PasswordChangeRequest(WireModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    new_password: Annotated[str, StringConstraints(min_length=12, max_length=128)]


class SessionResponse(WireModel):
    user: User
    expires_at: AwareDatetime
    csrf_token: str


# ------------------------------------------------- 列表（AUTH-06/AUTH-07）

Ownership = Literal["self", "unowned", "other"]


class EnterpriseSummary(WireModel):
    """列表不带 ``facts``：一次拉全量事实会让导航页变成画像下载。"""

    id: UUID
    name_synthetic: str
    period: Period
    ownership: Ownership


class EnterpriseSummaryList(WireModel):
    items: list[EnterpriseSummary]
    next_cursor: str | None


#: ``interrupted`` 由 D5 的中断扫描标记（E3 B2）。它只能在与契约 ``1.3.0-rc.1``
#: 同窗发布后才会真正出现——契约明确「不允许后端单边先行」，所以扫描默认关闭，
#: 见 ``RUN_LIFECYCLE_CONTRACT_ENABLED``。
RunStatus = Literal["queued", "running", "succeeded", "failed", "interrupted"]


class RunSummary(WireModel):
    id: UUID
    enterprise_id: UUID
    as_of: AwareDatetime
    created_at: AwareDatetime
    status: RunStatus
    report_available: bool


class RunSummaryList(WireModel):
    items: list[RunSummary]
    next_cursor: str | None


# ------------------------------------- 政策发现（E2 / #47，DISC-01—08）
#
# 候选阶段允许「字段还不知道」：原文没给的字段留空并进 ``missingFields``，
# 审核员补齐后才能提交。因此这里不能复用 ``PolicyImportMetadata``——那套 schema 里
# 标题、机关、日期全是必填，拿它当候选模型就只能编造缺失值。

DiscoveryRunStatus = Literal[
    "queued", "running", "succeeded", "partial_failed", "failed"
]
DiscoveryTerminalReason = Literal[
    "completed",
    "no_new_policy",
    "fetch_failed",
    "partial_failed",
    "budget_exceeded",
    "oversize",
    "timeout",
    "lock_lost",
    "never_started",
]
CandidateStatus = Literal[
    "pending_review", "extraction_failed", "submitted", "discarded", "expired"
]


class DiscoveryLimits(WireModel):
    """服务端可配置范围：设置接口回显它，前端据此禁用非法输入，不靠提示文案。"""

    min_interval_minutes: int
    max_interval_minutes: int
    max_source_urls: int
    max_candidates_per_run: int
    run_timeout_minutes: int
    run_token_budget: int
    candidate_token_budget: int
    max_response_bytes: int
    min_host_interval_seconds: int
    max_redirects: int


class DiscoverySettings(WireModel):
    enabled: bool
    source_urls: list[str]
    interval_minutes: int
    time_zone: str
    next_run_at: AwareDatetime | None
    limits: DiscoveryLimits


class DiscoverySettingsUpdate(WireModel):
    enabled: bool
    source_urls: list[str]
    interval_minutes: int
    time_zone: NonEmptyStr


class DiscoverySourceStatus(WireModel):
    url: str
    status: Literal["ok", "failed", "skipped"]
    links: int = 0
    candidates: int = 0
    #: 该来源下正文页抓取失败的篇数；栏目页成功、正文全挂时用它区分「无新政」。
    article_failures: int = 0
    error_category: str | None = None
    message: str | None = None


class DiscoveryRunAcceptance(WireModel):
    """「立即抓取」已受理：``runId`` 就是这次受理对应运行记录的 id。

    受理时先落一行 ``queued``，子进程要么把它改成 running 继续跑，要么因抢不到锁把它
    收成 failed/lock_lost——两种情况下 202 都能追到自己的结果（M2 在 #87 复审 P1）。
    """

    run_id: UUID
    status: Literal["started"]
    trigger: Literal["api"]
    #: 本次触发之后，下一次手动触发最早可行的时刻（限频窗口）。
    next_allowed_at: AwareDatetime


class DiscoveryRun(WireModel):
    id: UUID
    started_at: AwareDatetime
    finished_at: AwareDatetime | None
    status: DiscoveryRunStatus
    terminal_reason: DiscoveryTerminalReason | None
    sources_checked: int
    links_seen: int
    duplicates: int
    #: 正文指纹疑似重复的条数。这些页照常生成候选（页面也在 newCandidates 里），
    #: 只提示审核员比对，不自动合并；``duplicates`` 只统计确认重复。
    suspected_duplicates: int
    new_candidates: int
    failed_sources: int
    failed_articles: int
    tokens_used: int
    tokens_unknown: bool
    late_by_seconds: int | None
    source_status: list[DiscoverySourceStatus]
    detail: str | None


class DiscoveryRunList(WireModel):
    items: list[DiscoveryRun]
    next_cursor: str | None


class CandidateMetadata(WireModel):
    """候选阶段的元数据：字段名与 ``PolicyImportMetadata`` 一致，但都可以为空。

    比导入多两项：``version``（政策版本号，提交时必填）与 ``policyId``（提交到既有的
    哪条政策；为空表示新建一条）。两项都不由抓取器猜——原文没写就留给审核员。
    """

    version: str | None = None
    policy_id: UUID | None = None
    title: str | None = None
    policy_type: PolicyType | None = Field(default=None, alias="type")
    issuer: str | None = None
    region: str | None = None
    document_number: str | None = None
    applicable_entities: list[str] | None = None
    published_at: date | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    application_window: ApplicationWindow | None = None
    official_entry_url: str | None = None


class CandidateSummary(WireModel):
    id: UUID
    run_id: UUID
    revision: UUID
    status: CandidateStatus
    source_url: str
    fetched_at: AwareDatetime
    content_hash: Sha256Hex
    title: str | None
    policy_type: PolicyType | None = Field(default=None, alias="type")
    issuer: str | None
    missing_fields: list[str]
    #: 页面上的附件数量：列表页据此标出「必须打开附件核对」的候选。
    attachment_count: int = Field(ge=0)
    #: 看到了但无法记入候选的附件链接数（如 http://）：同样要提示，不能当没有附件。
    unsupported_attachment_count: int = Field(ge=0)
    duplicate_of: UUID | None
    #: 正文指纹命中的另一条候选。只表示「疑似重复」，不是已确认同文：不合并、不覆盖，
    #: 由审核员比对后决定丢弃还是分别提交。只有在能指到一条候选时才非空。
    suspected_duplicate_of: UUID | None
    suspected_duplicate_source_url: str | None
    existing_policy_id: UUID | None
    existing_version: str | None
    version_changed: bool
    submitted_policy_id: UUID | None
    submitted_version: str | None
    created_at: AwareDatetime


class CandidateList(WireModel):
    items: list[CandidateSummary]
    next_cursor: str | None


class CandidateDetail(WireModel):
    """候选详情：元数据、正文与抽取结果。``bodyText`` 是抓到的规范化正文，供人工核对。"""

    id: UUID
    run_id: UUID
    revision: UUID
    status: CandidateStatus
    source_url: str
    fetched_at: AwareDatetime
    content_hash: Sha256Hex
    raw_hash: str | None
    metadata: CandidateMetadata
    attachment_urls: list[str]
    #: 页面上看起来是附件、但地址不能进候选的链接（如 http://）；只留档与提示。
    unsupported_attachment_urls: list[str]
    missing_fields: list[str]
    body_text: str
    criteria: list[Criterion]
    validation_findings: list[ValidationFinding]
    usage: ModelUsage | None
    duplicate_of: UUID | None
    #: 候选的初始抽取来源：``rule_fallback`` 表示规则没命中、由句式兜底生成的「机器初稿」；
    #: null 表示普通抽取。编辑条件后仍保留这个标记，便于回溯来源（M2 在 #87 复审 P2）。
    extraction_mode: Literal["rule_fallback"] | None = None
    suspected_duplicate_of: UUID | None
    suspected_duplicate_source_url: str | None
    existing_policy_id: UUID | None
    existing_version: str | None
    version_changed: bool
    submitted_policy_id: UUID | None
    submitted_version: str | None
    discard_reason: str | None
    created_at: AwareDatetime
    updated_at: AwareDatetime


class CandidateUpdate(WireModel):
    """PATCH 候选：只改「人工确认的部分」，取证字段（URL/哈希/抓取时间）只读。"""

    metadata: CandidateMetadata
    criteria_drafts: list[CriterionDraft] | None = None


class DiscardCandidateInput(WireModel):
    reason: str | None = Field(default=None, max_length=500)
