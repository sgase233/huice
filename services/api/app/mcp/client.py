"""后端侧的 MCP host 客户端：按需拉起 ``app.mcp.server`` 并完成一次调用。

为什么用子进程 stdio：服务本身是同步 FastAPI（端点跑在线程池里），MCP 的官方客户端
是 asyncio 的；这里只需要「initialize → tools/list/tools/call」三步，用标准库的子进程
管道更简单，也不会把事件循环引进现有请求路径。

每次调用一个短生命周期子进程：没有常驻连接需要回收，超时由 ``subprocess.run`` 兜住。
工具目录（``tools/list``）进程内缓存——说明书只在进程启动后变一次。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

#: ``services/api``，子进程要靠它把 ``app`` 包导进来。
_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_TIMEOUT = 20.0

_catalog: list[dict[str, Any]] | None = None
_catalog_lock = threading.Lock()


class McpError(Exception):
    """MCP 调用失败（启动失败、超时、协议错误、工具校验不通过）。"""

    def __init__(self, kind: str) -> None:
        super().__init__(kind)
        self.kind = kind


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _exchange(messages: list[dict[str, Any]], timeout: float) -> list[dict[str, Any]]:
    """把三条消息一次写进 stdin，再按行收集带 id 的响应。"""

    payload = "\n".join(json.dumps(item, ensure_ascii=False) for item in messages) + "\n"
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "app.mcp.server"],
            input=payload,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(_ROOT),
            env=_environment(),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise McpError("timeout") from None
    except OSError:
        raise McpError("spawn_failed") from None

    if completed.returncode != 0:
        raise McpError("server_failed")

    responses: list[dict[str, Any]] = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict) and "id" in message:
            responses.append(message)
    return responses


def _handshake() -> list[dict[str, Any]]:
    return [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "huice-api", "version": "1.0.0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]


def _request(
    method: str, params: dict[str, Any] | None = None, *, timeout: float = DEFAULT_TIMEOUT
) -> dict[str, Any]:
    messages = _handshake() + [
        {"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}}
    ]
    responses = _exchange(messages, timeout)
    response = next((item for item in responses if item.get("id") == 2), None)
    if response is None:
        raise McpError("no_response")
    if "error" in response:
        raise McpError("rpc_error")
    return response.get("result") or {}


def list_tools(*, timeout: float = DEFAULT_TIMEOUT) -> list[dict[str, Any]]:
    """``tools/list``；进程内缓存。失败抛 ``McpError``，调用方退回规则层。"""

    global _catalog
    with _catalog_lock:
        if _catalog is None:
            result = _request("tools/list", timeout=timeout)
            tools = result.get("tools")
            if not isinstance(tools, list) or not tools:
                raise McpError("empty_catalog")
            _catalog = tools
        return _catalog


def reset_catalog() -> None:
    """测试用：清掉缓存的工具目录。"""

    global _catalog
    with _catalog_lock:
        _catalog = None


def call_tool(
    name: str, arguments: dict[str, Any], *, timeout: float = DEFAULT_TIMEOUT
) -> dict[str, Any]:
    """``tools/call``；工具返回 ``isError`` 时抛 ``McpError("tool_error")``。"""

    result = _request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
    if result.get("isError"):
        raise McpError("tool_error")
    content = result.get("content") or []
    if not content or not isinstance(content[0], dict):
        raise McpError("empty_result")
    text = content[0].get("text")
    if not isinstance(text, str):
        raise McpError("bad_result")
    try:
        payload = json.loads(text)
    except ValueError:
        raise McpError("bad_result") from None
    if not isinstance(payload, dict):
        raise McpError("bad_result")
    return payload
