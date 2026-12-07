"""工作台状态卡的事件模型与进程内分发。

边界（与设计文档一致）：

- 只承载展示字段：阶段、状态、序号、政策 id 与政策序号；不写业务内容、不落库；
- 发布失败只丢事件，业务请求照常完成；
- 首版单 worker：channel 与 operation 序号都是进程内存，重启即清空。

SSE 连接使用端口上的 ``asyncio.Queue``：业务线程通过 ``call_soon_threadsafe`` 投递，
不会因为空闲订阅占用同步线程池。单元测试可以在没有事件循环时用普通 ``queue.Queue``。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from queue import Empty, Full, Queue
from threading import Lock
from typing import Any, Literal
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

WorkbenchStage = Literal[
    "ingestion", "extraction", "profile", "explanation", "evaluation", "operation"
]
WorkbenchState = Literal["started", "completed", "degraded", "failed"]

#: 单条连接的队列长度；满时丢最旧，避免慢客户端拖住业务线程。
DEFAULT_QUEUE_SIZE = 64
#: channel 空闲多久后由下一次操作顺手清理（秒）。
DEFAULT_CHANNEL_TTL = 3600.0
#: operation 的序号记录保留多久（秒）。不能短于一次长耗时操作（导入/抽取/多政策分析），
#: 否则序号会在操作中途被清掉、从 1 重新开始，前端按 sequence 去重会乱序。
DEFAULT_OPERATION_TTL = 3600.0

_QUEUE_FULL = (Full, asyncio.QueueFull)
_QUEUE_EMPTY = (Empty, asyncio.QueueEmpty)


@dataclass(slots=True)
class Channel:
    id: UUID
    owner: str
    #: SSE 连接是 ``asyncio.Queue``；无事件循环的单元测试用 ``queue.Queue``。
    queue: Any
    created_at: float
    last_seen: float
    loop: Any = None


@dataclass(slots=True)
class _OperationState:
    sequence: int = 0
    last_used: float = 0.0


class WorkbenchHub:
    """进程内 channel 注册表与按 operation 分配的递增序号。"""

    def __init__(
        self,
        *,
        queue_size: int = DEFAULT_QUEUE_SIZE,
        channel_ttl: float = DEFAULT_CHANNEL_TTL,
        operation_ttl: float = DEFAULT_OPERATION_TTL,
        clock=time.monotonic,
    ) -> None:
        self._queue_size = queue_size
        self._channel_ttl = channel_ttl
        self._operation_ttl = operation_ttl
        self._clock = clock
        self._channels: dict[UUID, Channel] = {}
        self._operations: dict[UUID, _OperationState] = {}
        self._lock = Lock()

    # --- channel -----------------------------------------------------
    def open_channel(self, owner: str, *, loop: Any = None) -> Channel:
        now = self._clock()
        queue = asyncio.Queue(maxsize=self._queue_size) if loop is not None else Queue(
            maxsize=self._queue_size
        )
        with self._lock:
            self._purge_locked(now)
            channel = Channel(
                id=uuid4(),
                owner=owner,
                queue=queue,
                created_at=now,
                last_seen=now,
                loop=loop,
            )
            self._channels[channel.id] = channel
            return channel

    def channel_for(self, channel_id: UUID, owner: str) -> Channel | None:
        now = self._clock()
        with self._lock:
            channel = self._channels.get(channel_id)
            if channel is None:
                return None
            if now - channel.last_seen > self._channel_ttl:
                self._channels.pop(channel_id, None)
                return None
            if channel.owner != owner:
                return None
            channel.last_seen = now
            return channel

    def touch(self, channel_id: UUID) -> None:
        """心跳续期：空闲连接只要还在收心跳，就不算过期。"""

        with self._lock:
            channel = self._channels.get(channel_id)
            if channel is not None:
                channel.last_seen = self._clock()

    def close_channel(self, channel_id: UUID) -> None:
        with self._lock:
            self._channels.pop(channel_id, None)

    def publish(self, channel: Channel, event: dict) -> None:
        """非阻塞入队；队满丢最旧。任何异常都不向业务层传播。"""

        try:
            self._deliver(channel, event)
        except Exception:  # noqa: BLE001 - 展示层失败不能影响业务
            logger.warning("工作台事件入队失败 operation=%s", event.get("operationId"), exc_info=True)

    def publish_event(self, channel: Channel, operation_id: UUID, event: dict) -> None:
        """在同一把锁里「取号 + 投递」：并发阶段不会出现后取号先发布。"""

        now = self._clock()
        try:
            with self._lock:
                self._purge_locked(now)
                state = self._operations.setdefault(operation_id, _OperationState())
                state.sequence += 1
                state.last_used = now
                event["sequence"] = state.sequence
                self._deliver(channel, event)
        except Exception:  # noqa: BLE001 - 展示层失败不能影响业务
            logger.warning(
                "工作台事件发布失败 operation=%s stage=%s",
                operation_id,
                event.get("stage"),
                exc_info=True,
            )

    def _deliver(self, channel: Channel, event: dict) -> None:
        if channel.loop is not None:
            channel.loop.call_soon_threadsafe(self._put_drop, channel.queue, event)
            return
        self._put_drop(channel.queue, event)

    @staticmethod
    def _put_drop(queue: Any, event: dict) -> None:
        try:
            queue.put_nowait(event)
        except _QUEUE_FULL:
            try:
                queue.get_nowait()
            except _QUEUE_EMPTY:  # pragma: no cover - 竞态兜底
                pass
            try:
                queue.put_nowait(event)
            except _QUEUE_FULL:  # pragma: no cover - 并发下仍满时直接放弃
                logger.warning("工作台事件队列已满，丢弃事件 operation=%s", event.get("operationId"))

    # --- operation ---------------------------------------------------
    def next_sequence(self, operation_id: UUID) -> int:
        now = self._clock()
        with self._lock:
            self._purge_locked(now)
            state = self._operations.setdefault(operation_id, _OperationState())
            state.sequence += 1
            state.last_used = now
            return state.sequence

    def _purge_locked(self, now: float) -> None:
        stale_channels = [
            channel_id
            for channel_id, channel in self._channels.items()
            if now - channel.last_seen > self._channel_ttl
        ]
        for channel_id in stale_channels:
            self._channels.pop(channel_id, None)
        stale_operations = [
            operation_id
            for operation_id, state in self._operations.items()
            if now - state.last_used > self._operation_ttl
        ]
        for operation_id in stale_operations:
            self._operations.pop(operation_id, None)


@dataclass(slots=True)
class WorkbenchOperation:
    """一次业务请求绑定到某个 channel 的发布句柄。"""

    hub: WorkbenchHub
    channel: Channel
    operation_id: UUID

    def emit(
        self,
        stage: WorkbenchStage,
        state: WorkbenchState,
        *,
        policy_id: UUID | str | None = None,
        index: int | None = None,
        total: int | None = None,
    ) -> None:
        event = {
            "operationId": str(self.operation_id),
            "stage": stage,
            "state": state,
            "occurredAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        if policy_id is not None:
            event["policyId"] = str(policy_id)
        if index is not None:
            event["index"] = index
        if total is not None:
            event["total"] = total
        self.hub.publish_event(self.channel, self.operation_id, event)
