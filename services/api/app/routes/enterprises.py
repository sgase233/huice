"""企业画像接口：API-08 创建、API-09 读取、API-10 单条事实更新。

三条路由共用一个版本口径：``ETag`` 就是带双引号的 ``factVersion``，写请求的
``If-Match`` 必须原样回传。缺头 → 428，不是强标签 → 400，版本已变 → 409 并带
``currentVersion``；服务端从不「先读再无条件写」。``verified`` 只由服务端决定，
客户端即使传了也会被契约拒绝。
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Path, Query, Request, Response

from ..access import require_enterprise_access
from ..agents.profile import normalize_fact_update, normalize_profile
from ..demo_quota import DemoQuota
from ..errors import ApiProblem, trace_id_of
from ..identity import (
    Identity,
    demo_quota_claim,
    require_csrf,
    require_public_identity,
    require_writable_demo,
)
from ..schemas import (
    Enterprise,
    EnterpriseInput,
    EnterpriseSummaryList,
    FactBatchRequest,
    FactBatchResult,
    FactKey,
    FactUpdate,
)
from ..security import GatedRoute
from ..workbench.context import WORKBENCH_OPENAPI_EXTRA
from ..workbench.stages import workbench_stage
from .guards import require_idempotency_key

router = APIRouter(tags=["public"], route_class=GatedRoute)

_FACT_VERSION_RE = re.compile(r"^[a-f0-9]{64}$")


@router.get(
    "/enterprises",
    response_model=EnterpriseSummaryList,
    operation_id="listEnterprises",
    summary="AUTH-06",
)
def list_enterprises(
    request: Request,
    cursor: str | None = Query(default=None, min_length=1),
    limit: int = Query(default=20, ge=1, le=50),
) -> EnterpriseSummaryList:
    """归属过滤在服务端：企业用户至多一条、审核员全部、demo 仅无主。

    游标绑定身份与可见范围（``scope`` 进了签名摘要），拿别人的游标续页会 400，
    不会返回他人数据的下一页。
    """

    identity = require_public_identity(request)
    if identity.is_demo:
        scope = "unowned"
    elif identity.is_reviewer:
        scope = "all"
    else:
        scope = "owned"
    return request.app.state.repository.list_enterprises(
        scope=scope,
        viewer_user_id=identity.user_id,
        cursor=cursor,
        limit=limit,
    )


@router.post(
    "/enterprises",
    status_code=201,
    response_model=Enterprise,
    operation_id="createEnterprise",
    summary="API-08",
    openapi_extra=WORKBENCH_OPENAPI_EXTRA,
)
@workbench_stage("profile")
def create_enterprise(
    request: Request, response: Response, body: EnterpriseInput
) -> Enterprise:
    identity = require_public_identity(request)
    # 先校验再占额：参数不合法不该消耗演示配额（占额是原子的、昂贵的）。
    profile = normalize_profile(body)
    owner_user_id, demo_quota = _create_owner(request, identity)
    # 配额与企业在仓储的同一个事务里：任一步失败，企业没建成、名额也不会被扣。
    enterprise = request.app.state.repository.create_enterprise(
        profile=profile,
        trace_id=trace_id_of(request),
        owner_user_id=owner_user_id,
        demo_quota=demo_quota,
    )
    response.headers["ETag"] = f'"{enterprise.fact_version}"'
    return enterprise


def _create_owner(
    request: Request, identity: Identity
) -> tuple[UUID | None, DemoQuota | None]:
    """建样本的归属与配额：会话建自己的，demo 建无主的；两种写路径的校验不同。

    账号已经绑过企业时 409 而不是再建一家——``enterprise.owner_user_id`` 的部分唯一
    索引也会挡住，但那是并发兜底；正常情况下应该给一个说得清的错误。
    配额只**解析成参数**，不在这里占用：占额与建企业必须同事务。
    """

    if identity.is_user:
        if identity.enterprise_id is not None:
            raise ApiProblem(
                409,
                "ENTERPRISE_ALREADY_BOUND",
                "当前账号已绑定企业，不能重复创建；如需更新请调用 PATCH 事实接口。",
                {"enterpriseId": str(identity.enterprise_id)},
            )
        require_csrf(request, identity)
        return identity.user_id, None
    require_writable_demo(request, identity)
    return None, demo_quota_claim(request, identity)


@router.patch(
    "/enterprises/{enterpriseId}/facts",
    response_model=FactBatchResult,
    operation_id="applyFactBatch",
    summary="API-10b",
)
@workbench_stage("profile")
def apply_facts_batch(
    request: Request,
    response: Response,
    body: FactBatchRequest,
    enterpriseId: UUID = Path(),
) -> FactBatchResult:
    """批量原子保存（草稿「一次确认整批保存」）：全部成功或全部不保存。

    与单条 ``PATCH …/facts/{key}`` 的差别是**不带 If-Match**：草稿要覆盖提交时刻的最新值，
    用版本校验正好会把「草稿打开期间画像被改过」的场景挡掉。幂等靠 ``Idempotency-Key``，
    重复提交返回首次结果。任一字段不合法 → 422，且一个字节都不写。
    """

    identity = require_public_identity(request)
    require_enterprise_access(request, identity, enterpriseId, write=True)
    if identity.is_user:
        require_csrf(request, identity)
    else:
        require_writable_demo(request, identity)
    idempotency_key = require_idempotency_key(request)
    repository = request.app.state.repository

    current = repository.get_enterprise(enterpriseId)
    profile_period = (current.period.start_date, current.period.end_date)

    errors: list[dict[str, str]] = []
    facts = []
    seen: set[tuple[str, date, date]] = set()
    for index, item in enumerate(body.items):
        try:
            fact = normalize_fact_update(
                key=item.key,
                update=FactUpdate(
                    value=item.value, unit=item.unit, period=item.period, source=item.source
                ),
                profile_period=profile_period,
            )
        except ApiProblem as problem:
            for row in problem.details.get("fieldErrors") or [
                {"field": "value", "message": problem.message}
            ]:
                errors.append({"field": f"items[{index}].{row['field']}", "message": row["message"]})
            continue
        if fact.ref in seen:
            errors.append(
                {"field": f"items[{index}].period", "message": "同一字段与期间只能出现一次。"}
            )
            continue
        seen.add(fact.ref)
        facts.append(fact)

    if errors:
        raise ApiProblem(
            422,
            "VALIDATION_ERROR",
            "草稿里有不合法的项，整批未保存。",
            {"fieldErrors": errors},
        )

    fingerprint = hashlib.sha256(
        json.dumps(
            {
                # 企业 ID 与 source 都影响写入结果，必须进指纹：否则「同键同内容」的重放
                # 判定会把不同企业、不同来源的请求当成同一批。
                "enterprise": str(enterpriseId),
                "items": [
                    {
                        "key": item.key,
                        "value": item.value,
                        "unit": item.unit,
                        "start": item.period.start_date.isoformat(),
                        "end": item.period.end_date.isoformat(),
                        "source": item.source,
                    }
                    for item in body.items
                ],
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()

    payload = repository.apply_facts_batch(
        enterprise_id=enterpriseId,
        facts=facts,
        trace_id=trace_id_of(request),
        idempotency_key=idempotency_key,
        fingerprint=fingerprint,
    )
    response.headers["ETag"] = f"\"{payload['enterprise']['factVersion']}\""
    return FactBatchResult.model_validate(payload)


@router.get(
    "/enterprises/{enterpriseId}",
    response_model=Enterprise,
    operation_id="getEnterprise",
    summary="API-09",
)
def get_enterprise(
    request: Request, response: Response, enterpriseId: UUID = Path()
) -> Enterprise:
    identity = require_public_identity(request)
    require_enterprise_access(request, identity, enterpriseId, write=False)
    enterprise = request.app.state.repository.get_enterprise(enterpriseId)
    response.headers["ETag"] = f'"{enterprise.fact_version}"'
    return enterprise


@router.patch(
    "/enterprises/{enterpriseId}/facts/{factKey}",
    response_model=Enterprise,
    operation_id="updateFact",
    summary="API-10",
    openapi_extra=WORKBENCH_OPENAPI_EXTRA,
)
@workbench_stage("profile")
def update_fact(
    request: Request,
    response: Response,
    body: FactUpdate,
    enterpriseId: UUID = Path(),
    factKey: FactKey = Path(),
) -> Enterprise:
    identity = require_public_identity(request)
    require_enterprise_access(request, identity, enterpriseId, write=True)
    if identity.is_user:
        require_csrf(request, identity)
    else:
        require_writable_demo(request, identity)
    expected_version = _require_fact_version(request)
    repository = request.app.state.repository

    # 先读画像：既要 404，也要拿到画像年度来校验 region/industry 等年度范围键。
    current = repository.get_enterprise(enterpriseId)
    fact = normalize_fact_update(
        key=factKey,
        update=body,
        profile_period=(current.period.start_date, current.period.end_date),
    )
    enterprise = repository.update_fact(
        enterprise_id=enterpriseId,
        fact=fact,
        expected_fact_version=expected_version,
        trace_id=trace_id_of(request),
    )
    response.headers["ETag"] = f'"{enterprise.fact_version}"'
    return enterprise


@router.delete(
    "/enterprises/{enterpriseId}/facts/{factKey}",
    response_model=Enterprise,
    operation_id="deleteFact",
    summary="API-10",
)
def delete_fact(
    request: Request,
    response: Response,
    enterpriseId: UUID = Path(),
    factKey: FactKey = Path(),
    periodStart: date = Query(alias="periodStart"),
    periodEnd: date = Query(alias="periodEnd"),
) -> Enterprise:
    """删除一条事实（key + 精确期间）；鉴权、CSRF 与 If-Match 同 PATCH。

    删除后 ``factVersion`` 必变（除非并发冲突）。注册地与行业是画像的必填键，
    删除画像年度的那两条返回 422 ``FACT_REQUIRED``，应改用 PATCH 更正取值。
    """

    identity = require_public_identity(request)
    require_enterprise_access(request, identity, enterpriseId, write=True)
    if identity.is_user:
        require_csrf(request, identity)
    else:
        require_writable_demo(request, identity)
    if periodStart > periodEnd:
        raise ApiProblem(400, "INVALID_PERIOD", "开始日期不能晚于结束日期。")
    expected_version = _require_fact_version(request)
    enterprise = request.app.state.repository.delete_fact(
        enterprise_id=enterpriseId,
        fact_key=factKey,
        period_start=periodStart,
        period_end=periodEnd,
        expected_fact_version=expected_version,
        trace_id=trace_id_of(request),
    )
    response.headers["ETag"] = f'"{enterprise.fact_version}"'
    return enterprise


def _require_fact_version(request: Request) -> str:
    """解析 If-Match：只接受强 ETag，值必须是 64 位小写十六进制的 factVersion。"""

    raw = request.headers.get("if-match")
    if raw is None or not raw.strip():
        raise ApiProblem(
            428,
            "MISSING_IF_MATCH",
            "更新或删除事实必须带 If-Match：取自 API-08/API-09/上一次写响应的 ETag，原样回传。",
        )
    value = raw.strip()
    if value == "*" or value.upper().startswith("W/"):
        raise ApiProblem(400, "INVALID_IF_MATCH", "If-Match 只接受强 ETag，不接受 * 或弱校验。")
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if not _FACT_VERSION_RE.match(value):
        raise ApiProblem(400, "INVALID_IF_MATCH", "If-Match 不是合法的画像版本（factVersion）。")
    return value
