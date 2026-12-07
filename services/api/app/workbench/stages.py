"""给导入/抽取/画像保存路由发阶段事件的装饰器。

装饰器在**路由处理器内部**执行：演示门禁（GatedRoute）已经跑过，身份解析失败也会走
正常异常处理，不会因为多了工作台请求头改变鉴权状态码或门禁顺序。解析身份本身失败时
直接跳过事件，业务照旧抛原来的错误。
"""

from __future__ import annotations

import inspect
from functools import wraps

from fastapi import Request

from ..identity import resolve_identity
from .context import bind_operation
from .events import WorkbenchOperation


def _request_of(args: tuple, kwargs: dict) -> Request | None:
    for value in args:
        if isinstance(value, Request):
            return value
    for value in kwargs.values():
        if isinstance(value, Request):
            return value
    return None


def _operation_of(request: Request | None) -> WorkbenchOperation | None:
    if request is None:
        return None
    try:
        identity = resolve_identity(request)
    except Exception:  # noqa: BLE001 - 身份错误交给路由原有的异常链
        return None
    if identity is None:
        return None
    return bind_operation(request, identity)


def workbench_stage(stage: str):
    def decorator(endpoint):
        if inspect.iscoroutinefunction(endpoint):

            @wraps(endpoint)
            async def async_wrapper(*args, **kwargs):
                operation = _operation_of(_request_of(args, kwargs))
                if operation is not None:
                    operation.emit(stage, "started")  # type: ignore[arg-type]
                try:
                    result = await endpoint(*args, **kwargs)
                except Exception:
                    if operation is not None:
                        operation.emit(stage, "failed")  # type: ignore[arg-type]
                    raise
                if operation is not None:
                    operation.emit(stage, "completed")  # type: ignore[arg-type]
                return result

            return async_wrapper

        @wraps(endpoint)
        def wrapper(*args, **kwargs):
            operation = _operation_of(_request_of(args, kwargs))
            if operation is not None:
                operation.emit(stage, "started")  # type: ignore[arg-type]
            try:
                result = endpoint(*args, **kwargs)
            except Exception:
                if operation is not None:
                    operation.emit(stage, "failed")  # type: ignore[arg-type]
                raise
            if operation is not None:
                operation.emit(stage, "completed")  # type: ignore[arg-type]
            return result

        return wrapper

    return decorator
