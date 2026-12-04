"""惠说惠做的 MCP 工具层：stdio MCP server + 后端的 MCP host 客户端。

- ``server``：按 Model Context Protocol（JSON-RPC 2.0）暴露画像工具，可独立运行；
- ``client``：后端以子进程方式拉起 server，拉 ``tools/list``、执行 ``tools/call``。

工具本身的校验仍复用 ``app.assistant.model``：MCP 只负责「把工具交给模型、把调用带回来」。
"""
