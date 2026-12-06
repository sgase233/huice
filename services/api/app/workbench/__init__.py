"""工作台实时事件：进程内 channel hub 与 SSE 连接。

首版按**单 uvicorn worker** 设计：channel 与 operation 序号都在进程内存里，不落库、
不接 Redis。多 worker 部署必须另行接入共享转发与统一排序，否则事件会丢/乱序。
"""
