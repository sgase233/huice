"""按路径给导入/抽取/画像保存发阶段事件。

用原始 ASGI 中间件而不是 ``BaseHTTPMiddleware``：后者会包一层响应体迭代器，SSE
这类长连接容易受影响。没有工作台请求头时完全透明。
"""

from __future__ import annotations

from starlette.requests import Request

from ..identity import resolve_identity
from .context import CHANNEL_HEADER, OPERATION_HEADER, bind_operation, stage_for_request


class WorkbenchStageMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        stage = stage_for_request(request)
        if stage is None or not request.headers.get(CHANNEL_HEADER) or not request.headers.get(
            OPERATION_HEADER
        ):
            await self.app(scope, receive, send)
            return

        identity = resolve_identity(request)
        if identity is None or identity.kind not in {"user", "demo"}:
            await self.app(scope, receive, send)
            return
        operation = bind_operation(request, identity)
        if operation is None:
            await self.app(scope, receive, send)
            return

        operation.emit(stage, "started")  # type: ignore[arg-type]
        status: int | None = None

        async def send_with_status(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_with_status)
        except Exception:
            operation.emit(stage, "failed")  # type: ignore[arg-type]
            raise
        if status is not None and status < 400:
            operation.emit(stage, "completed")  # type: ignore[arg-type]
        else:
            operation.emit(stage, "failed")  # type: ignore[arg-type]
