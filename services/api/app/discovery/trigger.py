"""后台「立即抓取」的启动器：从 API 进程拉起一次强制运行。

# 为什么用子进程

发现运行一轮最长 30 分钟、会做几十次外部请求。放进 API 进程里跑会占住单 worker 的
事件循环或线程，还会跟着 API 的重启一起腰斩。所以这里只做一件事：用**同一个解释器、
同一份环境变量**起一个 `python -m app.discovery --force --trigger api` 子进程，随后立即
返回；真正的互斥交给库层 advisory lock（本 unit、手工 CLI、定时器三者共用），所以即使
两个请求同时到达，也只会有一个真正运行。

# 频率

限频不在这里做——路由层按 `discovery_run` 里最近一次 `trigger='api'` 的记录判断，
这样重启进程不会把限频清零，也能在运行记录里看到「谁在什么时候手动触发过」。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

#: ``services/api``（``.../services/api/app/discovery/trigger.py`` 往上三层到 ``api``）。
_API_DIR = Path(__file__).resolve().parents[2]
#: 仓库根：``services/api`` 再往上一层。
REPO_ROOT = _API_DIR.parents[1]

assert (_API_DIR / "app" / "discovery" / "trigger.py").is_file(), "子进程的 PYTHONPATH 指错了目录"


def spawn_forced_run(run_id: "UUID") -> None:
    """拉起一次强制运行并立即返回；不在父进程等待结果。

    ``run_id`` 是受理时已落库的 queued 行：子进程拿到锁后就地把它改成 running。
    """

    environment = dict(os.environ)
    # 与 huice-discovery.service 的 PYTHONPATH 等价：让子进程能 import app 包。
    environment["PYTHONPATH"] = str(_API_DIR)
    subprocess.Popen(
        [
            sys.executable,
            "-m",
            "app.discovery",
            "--force",
            "--trigger",
            "api",
            "--run-id",
            str(run_id),
            "--json",
        ],
        cwd=str(REPO_ROOT),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # 与 API 进程解耦：API 重启不连带杀掉本轮抓取
        close_fds=True,
    )
