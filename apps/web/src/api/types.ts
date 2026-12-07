// Generated from contracts/openapi.yaml by contracts/generate_types.py; do not edit manually.
// Wire types only: semantic validation and HTTP calls remain to be implemented.

export type UUID = string;

export type WorkbenchAgentStage = "ingestion" | "extraction" | "profile" | "explanation" | "evaluation" | "operation";

export type WorkbenchAgentState = "started" | "completed" | "degraded" | "failed";

export type WorkbenchAgentReady = {
  channelId: UUID;
};

export type WorkbenchAgentEvent = {
  operationId: UUID;
  sequence: number;
  stage: WorkbenchAgentStage;
  state: WorkbenchAgentState;
  occurredAt: Timestamp;
  policyId?: UUID;
  index?: number;
  total?: number;
};

export type Date = string;

export type Timestamp = string;

export type DecimalString = string;

export type OfficialUrl = string;

export type Period = {
  startDate: Date;
  endDate: Date;
};

export type FactKey = "region" | "industry" | "establishedDate" | "taxableIncome" | "rdExpense" | "rdActivity" | "employeeCountStart" | "employeeCountEnd" | "assetsStart" | "assetsEnd" | "revenue" | "equityFinancing" | "rdExpenseIncrease" | "rdExpenseRevenueRatio" | "rdAddDeductionClaimed" | "creditRecord" | "specificMarketSince" | "independentLegalEntity";

export type FactUnit = "code" | "date" | "CNY" | "boolean" | "person" | "ratio";

export type AssessmentResult = "satisfied" | "not_satisfied" | "insufficient_evidence" | "conflict";

export type Validity = "current" | "stale";

export type PolicyStatus = "published" | "closed";

export type DraftStatus = "pending_parse" | "pending_review" | "published" | "closed";

export type PolicyType = "tax" | "grant";

export type AgentStatus = "ok" | "needs_review" | "retryable_error" | "fatal_error";

export type FactSource = "user_input" | "synthetic_material";

export type Comparator = "lt" | "lte" | "eq" | "gte" | "gt" | "ne";

export type FactRef = {
  key: FactKey;
  period: Period;
};

export type FactInput = {
  key: FactKey;
  value: (string) | (boolean) | (null);
  unit: FactUnit;
  period: Period;
  source: FactSource;
};

export type EnterpriseFact = {
  key: FactKey;
  value: (string) | (boolean) | (null);
  unit: FactUnit;
  period: Period;
  source: FactSource;
  verified: boolean;
};

export type FactUpdate = {
  value: (string) | (boolean) | (null);
  unit: FactUnit;
  period: Period;
  source: FactSource;
};

export type EnterpriseInput = {
  nameSynthetic: string;
  period: Period;
  facts: Array<FactInput>;
};

export type Enterprise = {
  id: UUID;
  nameSynthetic: string;
  period: Period;
  facts: Array<EnterpriseFact>;
  factVersion: string;
};

export type ApplicationWindow = {
  opensAt: Timestamp;
  closesAt: Timestamp;
};

export type SourceSpan = {
  sourceId: UUID;
  sourceUrl: OfficialUrl;
  sourceVersion: string;
  page: (number) | (null);
  section: (string) | (null);
  quote: string;
  textHash: string;
};

export type EvidenceRef = {
  policyId: UUID;
  sourceId: UUID;
  sourceUrl: OfficialUrl;
  sourceVersion: string;
  page: (number) | (null);
  section: (string) | (null);
  quote: string;
  textHash: string;
};

export type SourceDocument = {
  id: UUID;
  kind: "body" | "attachment";
  sourceUrl: OfficialUrl;
  title: string;
  fetchedAt: Timestamp;
  contentHash: string;
  text: string;
};

export type ExpressionPeriod = ("assessment") | (Period);

export type Expression = (AndExpression) | (OrExpression) | (NotExpression) | (CompareExpression) | (DateExpression) | (IndustryExclusionExpression) | (QuarterlyAverageExpression) | (ManualReviewExpression);

export type AndExpression = {
  op: "and";
  children: Array<Expression>;
};

export type OrExpression = {
  op: "or";
  children: Array<Expression>;
};

export type NotExpression = {
  op: "not";
  child: Expression;
};

export type CompareExpression = {
  op: "compare";
  factKey: FactKey;
  period: ExpressionPeriod;
  comparator: Comparator;
  value: (string) | (boolean);
  unit: FactUnit;
};

export type DateExpression = {
  op: "date";
  factKey: "establishedDate" | "specificMarketSince";
  period: ExpressionPeriod;
  comparator: Comparator;
  value: Date;
};

export type IndustryExclusionExpression = {
  op: "industry_exclusion";
  factKey: "industry";
  period: ExpressionPeriod;
  excluded: Array<string>;
};

export type QuarterlyAverageExpression = {
  op: "quarterly_average";
  metric: "employeeCount" | "assets";
  period: ExpressionPeriod;
  comparator: Comparator;
  value: DecimalString;
  unit: "person" | "CNY";
};

export type ManualReviewExpression = {
  op: "manual_review";
  reason: string;
};

export type CriterionDraft = {
  id: UUID;
  title: string;
  expression: Expression;
  sourceSpans: Array<SourceSpan>;
  reviewFinding: "none" | "conflict";
};

export type Criterion = {
  id: UUID;
  title: string;
  expression: Expression;
  sourceSpans: Array<SourceSpan>;
  reviewFinding: "none" | "conflict";
  relationship?: OutcomeRelationship;
  mutexGroup?: (string) | (null);
  benefitAmount?: (string) | (null);
  benefitRatio?: (string) | (null);
  benefitBase?: (FactKey) | (null);
  benefitCap?: (string) | (null);
  benefitNote?: (string) | (null);
  validationStatus: "pending" | "passed" | "failed";
};

export type OutcomeType = "tax_benefit" | "funding" | "other";

export type OutcomeRelationship = "unspecified" | "exclusive" | "stackable";

export type OutcomeWhen = {
  all: Array<UUID>;
  any: Array<UUID>;
  none: Array<UUID>;
};

export type OutcomeDraft = {
  outcomeId: UUID;
  title: string;
  description: string;
  outcomeType: OutcomeType;
  when: OutcomeWhen;
  sourceSpans: Array<SourceSpan>;
  reviewFinding: "none" | "conflict";
  relationship?: OutcomeRelationship;
  mutexGroup?: (string) | (null);
  benefitAmount?: (string) | (null);
  benefitRatio?: (string) | (null);
  benefitBase?: (FactKey) | (null);
  benefitCap?: (string) | (null);
  benefitNote?: (string) | (null);
};

export type PolicyOutcome = {
  outcomeId: UUID;
  title: string;
  description: string;
  outcomeType: OutcomeType;
  when: OutcomeWhen;
  sourceSpans: Array<SourceSpan>;
  reviewFinding: "none" | "conflict";
  relationship?: OutcomeRelationship;
  mutexGroup?: (string) | (null);
  benefitAmount?: (string) | (null);
  benefitRatio?: (string) | (null);
  benefitBase?: (FactKey) | (null);
  benefitCap?: (string) | (null);
  benefitNote?: (string) | (null);
  validationStatus: "pending" | "passed" | "failed";
};

export type OutcomeStatus = "matched" | "not_matched" | "insufficient_evidence" | "conflict";

export type OutcomeConditionResult = {
  criterionId: UUID;
  result: AssessmentResult;
};

export type OutcomeAssessment = {
  outcomeId: UUID;
  title: string;
  description: string;
  outcomeType: OutcomeType;
  status: OutcomeStatus;
  relationship?: OutcomeRelationship;
  note?: (string) | (null);
  conditions: Array<OutcomeConditionResult>;
  factRefs: Array<FactRef>;
  missing: Array<FactRef>;
  evidenceRefs: Array<EvidenceRef>;
  policyAmount?: (string) | (null);
  estimatedAmount?: (string) | (null);
  estimateNote?: (string) | (null);
};

export type ValidationFinding = {
  criterionId: (UUID) | (null);
  code: string;
  message: string;
  sourceSpans: Array<SourceSpan>;
};

export type PreparationTemplateItem = {
  title: string;
  description: string;
  requiredFactRefs: Array<FactRef>;
};

export type PreparationItem = {
  materialId: string;
  title: string;
  description: string;
  requiredFactRefs: Array<FactRef>;
  missing: boolean;
  status: "facts_filled" | "facts_missing" | "manual_check" | "policy_closed";
};

export type PreparationTemplate = {
  type: PolicyType;
  handlingMode: "tax_self_assessment" | "grant_application";
  officialEntryUrl: OfficialUrl;
  deadline: (Timestamp) | (null);
  items: Array<PreparationTemplateItem>;
};

export type Preparation = {
  type: PolicyType;
  handlingMode: "tax_self_assessment" | "grant_application";
  officialEntryUrl: OfficialUrl;
  deadline: (Timestamp) | (null);
  items: Array<PreparationItem>;
};

export type PolicyImportMetadata = {
  policyId?: UUID;
  version: string;
  title: string;
  type: PolicyType;
  issuer: string;
  region: string;
  documentNumber: (string) | (null);
  applicableEntities: Array<string>;
  publishedAt: Date;
  effectiveFrom: Date;
  effectiveTo: (Date) | (null);
  applicationWindow: (ApplicationWindow) | (null);
  sourceUrl: OfficialUrl;
  officialEntryUrl: OfficialUrl;
};

export type PolicySummary = {
  id: UUID;
  title: string;
  type: PolicyType;
  issuer: string;
  region: string;
  version: string;
  status: PolicyStatus;
  effectiveFrom: Date;
  effectiveTo: (Date) | (null);
  applicationWindow: (ApplicationWindow) | (null);
  sourceUrl: OfficialUrl;
  dateProvenance?: (DateProvenance) | (null);
};

export type PolicyDetail = {
  id: UUID;
  title: string;
  type: PolicyType;
  issuer: string;
  region: string;
  version: string;
  status: PolicyStatus;
  effectiveFrom: Date;
  effectiveTo: (Date) | (null);
  applicationWindow: (ApplicationWindow) | (null);
  sourceUrl: OfficialUrl;
  documentNumber: (string) | (null);
  applicableEntities: Array<string>;
  publishedAt: Date;
  officialEntryUrl: OfficialUrl;
  sources: Array<SourceDocument>;
  criteria: Array<PublishedCriterion>;
  outcomes?: Array<PolicyOutcome>;
  preparationTemplate: PreparationTemplate;
  dateProvenance?: (DateProvenance) | (null);
};

export type PolicyDraft = {
  id: UUID;
  version: string;
  title: string;
  type: PolicyType;
  issuer: string;
  region: string;
  documentNumber: (string) | (null);
  applicableEntities: Array<string>;
  publishedAt: Date;
  effectiveFrom: Date;
  effectiveTo: (Date) | (null);
  applicationWindow: (ApplicationWindow) | (null);
  sourceUrl: OfficialUrl;
  officialEntryUrl: OfficialUrl;
  status: DraftStatus;
  revision: UUID;
  sources: Array<SourceDocument>;
  criteria: Array<Criterion>;
  outcomes?: Array<PolicyOutcome>;
  validationFindings: Array<ValidationFinding>;
  dateProvenance?: (DateProvenance) | (null);
};

export type PolicyList = {
  items: Array<PolicySummary>;
  nextCursor: (string) | (null);
};

export type PolicyDraftList = {
  items: Array<PolicyDraft>;
  nextCursor: (string) | (null);
};

export type ModelUsage = {
  mode: "deepseek" | "fixture" | "saved";
  modelVersion: (string) | (null);
  inputTokens: number;
  outputTokens: number;
  elapsedMs: number;
  tokensUnknown?: boolean;
};

export type ExtractPolicyInput = {
  version: string;
  modelVersion?: string;
};

export type ExtractionResult = {
  draft: PolicyDraft;
  criteriaDrafts: Array<Criterion>;
  validationFindings: Array<ValidationFinding>;
  usage: ModelUsage;
};

export type SaveCriteriaInput = {
  version: string;
  criteria: Array<CriterionDraft>;
  outcomes?: (Array<OutcomeDraft>) | (null);
};

export type SaveCriteriaResult = {
  draft: PolicyDraft;
  criteria: Array<Criterion>;
  outcomes?: Array<PolicyOutcome>;
  validationFindings: Array<ValidationFinding>;
};

export type PublishPolicyInput = {
  version: string;
  reviewConfirmed: true;
};

export type NextQuestion = {
  factRef: FactRef;
  prompt: string;
  reason: string;
  rank: number;
};

export type StaleReason = {
  code: "policy_changed" | "fact_changed" | "window_closed" | "policy_expired" | "valid_until_passed";
  message: string;
  changedCriterionIds: Array<UUID>;
  changedFactRefs: Array<FactRef>;
};

export type CalculationInput = {
  factRef: FactRef;
  value: (DecimalString) | (null);
};

export type Calculation = {
  formula: string;
  inputs: Array<CalculationInput>;
  intermediateValues: Array<DecimalString>;
  value: (DecimalString) | (null);
  unit: FactUnit;
};

export type CriterionResult = {
  criterionId: UUID;
  result: AssessmentResult;
  reason: string;
  factRefs: Array<FactRef>;
  evidenceRefs: Array<EvidenceRef>;
  calculation: (Calculation) | (null);
};

export type PolicyAssessment = {
  policyId: UUID;
  result: AssessmentResult;
  validity: Validity;
  staleReasons: Array<StaleReason>;
  criteriaResults: Array<CriterionResult>;
  missingFacts: Array<FactRef>;
  nextQuestion: (NextQuestion) | (null);
  validUntil: (Timestamp) | (null);
  preparation: Preparation;
  outcomes?: Array<OutcomeAssessment>;
  benefitSummary?: (string) | (null);
  explanation: string;
  explanationMode: "deepseek" | "saved" | "fixture";
  warnings: Array<string>;
};

export type AssessmentInput = {
  enterpriseId: UUID;
  policyIds: Array<UUID>;
  asOf: Timestamp;
  period: Period;
  supersedesRunId?: UUID;
  skippedFactRefs?: Array<FactRef>;
};

export type AssessmentRun = {
  id: UUID;
  enterpriseId: UUID;
  period: Period;
  asOf: Timestamp;
  createdAt: Timestamp;
  policyVersionMap: {
  [key: string]: string;
};
  factVersion: string;
  ruleVersion: string;
  supersedesRunId: (UUID) | (null);
  assessments: Array<PolicyAssessment>;
};

export type TraceStep = {
  sequence: number;
  stage: "ingestion" | "extraction" | "citation_validation" | "human_review" | "profile" | "retrieval" | "evaluation" | "questioning" | "explanation";
  status: AgentStatus;
  inputSummary: string;
  outputSummary: string;
  objectRefs: Array<TraceObjectRef>;
  policyId: (UUID) | (null);
  policyVersion: (string) | (null);
  modelOrRuleVersion: string;
  elapsedMs: number;
  errorCode: (string) | (null);
  humanAction: (string) | (null);
};

export type TraceObjectRef = {
  type: "enterprise" | "policy" | "policyVersion";
  id: UUID;
};

export type TraceResponse = {
  steps: Array<TraceStep>;
};

export type ApiError = {
  error: {
  code: string;
  message: string;
  details: {
  [key: string]: unknown;
};
};
  traceId: UUID;
};

export type HealthResponse = {
  status: "ok";
  version: string;
};

export type PublishedCriterion = {
  id: UUID;
  title: string;
  expression: Expression;
  sourceSpans: Array<SourceSpan>;
  reviewFinding: "none" | "conflict";
  validationStatus: "passed";
};

export type UserRole = "enterprise" | "reviewer";

export type User = {
  id: UUID;
  username: string;
  role: UserRole;
  enterpriseId: (UUID) | (null);
};

export type RegisterRequest = {
  username: string;
  password: string;
  enterprise?: EnterpriseInput;
  reviewerSignupKey?: string;
};

export type RegisterResponse = {
  user: User;
};

export type LoginRequest = {
  username: string;
  password: string;
};

export type PasswordChangeRequest = {
  currentPassword: string;
  newPassword: string;
};

export type SessionResponse = {
  user: User;
  expiresAt: Timestamp;
  csrfToken: string;
};

export type Ownership = "self" | "unowned" | "other";

export type EnterpriseSummary = {
  id: UUID;
  nameSynthetic: string;
  period: Period;
  ownership: Ownership;
};

export type EnterpriseSummaryList = {
  items: Array<EnterpriseSummary>;
  nextCursor: (string) | (null);
};

export type RunStatus = "queued" | "running" | "succeeded" | "failed";

export type RunSummary = {
  id: UUID;
  enterpriseId: UUID;
  asOf: Timestamp;
  createdAt: Timestamp;
  status: RunStatus;
  reportAvailable: boolean;
};

export type RunSummaryList = {
  items: Array<RunSummary>;
  nextCursor: (string) | (null);
};

export type MetricAvailability = {
  state: "precise" | "partial" | "not_collected";
  coverageFrom?: (Timestamp) | (null);
  reason?: (string) | (null);
};

export type ReviewWorkloadDay = {
  date: string;
  newDrafts: number;
  reviewsCompleted: (number) | (null);
  pendingAtEndOfDay: (number) | (null);
  availability: {
  [key: string]: MetricAvailability;
};
  dayOpen: boolean;
};

export type ReviewWorkloadResponse = {
  from: string;
  to: string;
  timeZone: "Asia/Shanghai";
  generatedAt: Timestamp;
  days: Array<ReviewWorkloadDay>;
};

export type AssessmentRunsDay = {
  date: string;
  total: (number) | (null);
  succeeded: (number) | (null);
  failed: (number) | (null);
  unfinished: (number) | (null);
  durationSampleCount: number;
  avgDurationMs: (number) | (null);
  availability: {
  [key: string]: MetricAvailability;
};
  dayOpen: boolean;
};

export type AssessmentRunsResponse = {
  from: string;
  to: string;
  timeZone: "Asia/Shanghai";
  generatedAt: Timestamp;
  days: Array<AssessmentRunsDay>;
};

export type CompletenessStatus = "filled" | "filled_unverified" | "answered_unknown" | "not_answered" | "not_applicable" | "applicability_unknown" | "not_due";

export type CompletenessUnit = {
  factKey: string;
  periodStart: string;
  periodEnd: string;
  group: "basic" | "operation" | "rd" | "credit" | "other";
  status: CompletenessStatus;
};

export type CompletenessGroup = {
  key: "basic" | "operation" | "rd" | "credit" | "other";
  label: string;
  applicableCount: number;
  filledCount: number;
  ratio: (number) | (null);
};

export type CompletenessManualReview = {
  policyId: UUID;
  policyVersion: string;
  criterionId: (UUID) | (null);
  title: string;
  reason: string;
};

export type CompletenessTotals = {
  applicableCount: number;
  filledCount: number;
  ratio: (number) | (null);
  answeredUnknownCount: number;
  notDueCount: number;
  notApplicableCount: number;
  applicabilityUnknownCount: number;
};

export type CompletenessScope = {
  mode: "profile" | "run" | "explicit";
  policyVersions: {
  [key: string]: string;
};
};

export type CompletenessResponse = {
  enterpriseId: UUID;
  asOf: Timestamp;
  scope: CompletenessScope;
  definitionVersion: "d4.static.v1";
  applicabilityMode: "static";
  units: Array<CompletenessUnit>;
  groups: Array<CompletenessGroup>;
  totals: CompletenessTotals;
  manualReview: Array<CompletenessManualReview>;
  generatedAt: Timestamp;
};

export type DateProvenanceStatus = "verified" | "derived" | "unverified" | "not_applicable" | "unknown";

export type DateProvenanceField = {
  status: DateProvenanceStatus;
  source?: ("body" | "attachment") | (null);
  locator?: (string) | (null);
  basis?: (string) | (null);
  derivedFrom?: (string) | (null);
  note?: (string) | (null);
};

export type DateProvenance = {
  version: number;
  effectiveFrom?: (DateProvenanceField) | (null);
  effectiveTo?: (DateProvenanceField) | (null);
  applicationWindow?: (DateProvenanceField) | (null);
  note?: (string) | (null);
};
