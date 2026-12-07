"""工作台智能体事件的 SSE 通道（API 草案）。

- 认证沿用公开业务接口：登录会话或 demo 会话；GET 不要求 CSRF；
- 首帧是 ``ready``（带 channelId），之后是 ``agent`` 事件；15 秒无事件发一行心跳；
- **异步等待**：空闲连接不占用同步线程池；心跳同时续期 channel TTL；
- 事件不落库、不补发，最终结果以业务响应为准。
"""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse

from ..identity import require_public_identity
from ..security import GatedRoute
from ..workbench.context import owner_key
from ..workbench.events import Channel, WorkbenchHub

router = APIRouter(tags=["public"], route_class=GatedRoute)

#: 心跳间隔；必须小于 nginx 的 proxy_read_timeout。
HEARTBEAT_SECONDS = 15.0


def _frame(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _stream(channel: Channel, hub: WorkbenchHub):
    try:
        yield "retry: 3000\n\n"
        yield _frame("ready", {"channelId": str(channel.id)})
        while True:
            try:
                event = await asyncio.wait_for(
                    channel.queue.get(), timeout=HEARTBEAT_SECONDS
                )
            except TimeoutError:
                hub.touch(channel.id)
                yield ": ping\n\n"
                continue
            hub.touch(channel.id)
            yield _frame("agent", event)
    finally:
        hub.close_channel(channel.id)


@router.get(
    "/workbench/agent-events",
    operation_id="subscribeWorkbenchAgentEvents",
    summary="工作台智能体事件（SSE）",
    responses={
        200: {
            "description": "text/event-stream：首个事件为 ready，其后为 agent 事件。",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def subscribe_workbench_agent_events(request: Request) -> StreamingResponse:
    # 身份解析会同步查会话库：放进线程池，避免慢查询阻塞单 worker 的事件循环。
    identity = await run_in_threadpool(require_public_identity, request)
    hub: WorkbenchHub = request.app.state.workbench_hub
    channel = hub.open_channel(owner_key(identity), loop=asyncio.get_running_loop())
    return StreamingResponse(
        _stream(channel, hub),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
