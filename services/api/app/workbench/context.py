"""把一次业务请求绑定到工作台 channel。

请求头都是**可选**的：缺失、格式不对、channel 不属于当前会话时一律返回 ``None``，
业务继续执行但不发事件——这是旧客户端的兼容路径。
"""

from __future__ import annotations

from uuid import UUID

from fastapi import Request

from ..identity import Identity
from .events import WorkbenchHub, WorkbenchOperation

CHANNEL_HEADER = "X-Workbench-Channel"
OPERATION_HEADER = "X-Operation-Id"

#: 让 FastAPI 生成的 `/openapi.json` 与 `contracts/openapi.yaml` 对这两个可选头一致。
WORKBENCH_OPENAPI_EXTRA = {
    "parameters": [
        {
            "name": CHANNEL_HEADER,
            "in": "header",
            "required": False,
            "description": "工作台 SSE 连接的 channelId（UUID）。缺失、格式错误或不属于当前会话时忽略，业务照常执行。",
            "schema": {"type": "string", "format": "uuid"},
        },
        {
            "name": OPERATION_HEADER,
            "in": "header",
            "required": False,
            "description": "前端为一次用户操作生成的 UUID；同一次多政策分析沿用。缺失或格式错误时忽略。",
            "schema": {"type": "string", "format": "uuid"},
        },
    ]
}


def owner_key(identity: Identity) -> str:
    """channel 归属：登录账号用 user_id，demo 会话用 demo_sid。"""

    if identity.user_id is not None:
        return f"user:{identity.user_id}"
    if identity.demo_sid:
        return f"demo:{identity.demo_sid}"
    return "anonymous"


def bind_operation(request: Request, identity: Identity) -> WorkbenchOperation | None:
    """按请求头绑定 operation；任何一步不合法都返回 None（不发事件、不报错）。"""

    hub: WorkbenchHub | None = getattr(request.app.state, "workbench_hub", None)
    if hub is None:
        return None
    raw_channel = request.headers.get(CHANNEL_HEADER)
    raw_operation = request.headers.get(OPERATION_HEADER)
    if not raw_channel or not raw_operation:
        return None
    try:
        channel_id = UUID(raw_channel)
        operation_id = UUID(raw_operation)
    except (ValueError, AttributeError):
        return None
    channel = hub.channel_for(channel_id, owner_key(identity))
    if channel is None:
        return None
    return WorkbenchOperation(hub=hub, channel=channel, operation_id=operation_id)

