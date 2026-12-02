"""DISC-09「立即抓取」：受理、陈旧记录、限频与启动器。

路由只依赖三样东西：``get_settings()`` 的 enabled、``latest_run()`` 的最近记录、
``discovery_lock_held()`` / ``claim_manual_trigger()``，以及 ``app.state.discovery_launcher``。
真正的抓取跑在子进程里，测试里换成记录器，不启动外部进程。

启动器本身另有两条用例：一条断言子进程的工作目录与 PYTHONPATH 算对了（#87 复审 P1：
原来是 ``parents[3]``，指到 ``services`` 去了），一条真的用这组参数跑 ``--help``，
证明子进程能 import ``app.discovery``。
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.discovery import trigger

PASSWORD = "correct-horse-battery-9"
ORIGIN = "http://127.0.0.1:5173"
WINDOW = 600
GRACE = 120


class StubDiscovery:
    """只实现路由用到的方法；``runs`` 按起始时间倒序。"""

    def __init__(
        self,
        *,
        enabled: bool = True,
        runs: list[dict] | None = None,
        locked: bool = False,
        can_claim: bool = True,
        last_manual: datetime | None = None,
    ) -> None:
        self.enabled = enabled
        self.runs = runs or []
        self.locked = locked
        self.can_claim = can_claim
        self.last_manual = last_manual
        self.claimed: datetime | None = None
        self.queued: list[tuple] = []
        self.swept: list = []
        self.dropped: list = []
        self.released: list = []

    def get_settings(self) -> dict:
        return {"enabled": self.enabled}

    def latest_run(self, *, trigger: str | None = None) -> dict | None:
        for row in self.runs:
            if trigger is None or row["trigger"] == trigger:
                return row
        return None

    def discovery_lock_held(self) -> bool:
        return self.locked

    def claim_manual_trigger(self, *, window_seconds: int) -> datetime | None:
        if not self.can_claim:
            return None
        self.claimed = datetime.now(timezone.utc)
        return self.claimed

    def manual_trigger_at(self) -> datetime | None:
        return self.last_manual

    def queue_run(self, *, run_id, trigger: str, accepted_at: datetime) -> None:
        self.queued.append((run_id, trigger))

    def drop_queued_run(self, *, run_id) -> None:
        self.dropped.append(run_id)

    def release_manual_trigger(self, *, claimed_at: datetime) -> None:
        self.released.append(claimed_at)

    def close_stale_queued(self, *, now: datetime, older_than_seconds: int = 600) -> int:
        self.swept.append(now)
        return 0


def _run_row(*, trigger: str, seconds_ago: float, status: str = "succeeded") -> dict:
    return {
        "id": "00000000-0000-4000-8000-000000000001",
        "trigger": trigger,
        "status": status,
        "started_at": datetime.now(timezone.utc) - timedelta(seconds=seconds_ago),
    }


@pytest.fixture
def reviewer(app, accounts):
    """审核员会话：登录拿 CSRF，随后所有请求默认带 Origin 与 CSRF。"""

    accounts.seed_user("reviewer.trigger", role="reviewer")
    client = TestClient(app, headers={"Origin": ORIGIN})
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "reviewer.trigger", "password": PASSWORD},
    )
    assert response.status_code == 200, response.text
    client.headers["X-CSRF-Token"] = response.json()["csrfToken"]
    return client


@pytest.fixture
def launcher(app):
    calls: list = []

    def record(run_id) -> None:
        calls.append(run_id)

    app.state.discovery_launcher = record
    return calls


def _start(client: TestClient):
    return client.post("/api/v1/admin/discovery/runs")


# ------------------------------------------------------------------ 受理


def test_a_manual_run_is_accepted_and_launched_once(app, reviewer, launcher):
    app.state.discovery = StubDiscovery()

    response = _start(reviewer)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "started"
    assert body["trigger"] == "api"
    assert body["runId"] == str(launcher[0])
    next_allowed = datetime.fromisoformat(body["nextAllowedAt"].replace("Z", "+00:00"))
    assert timedelta(seconds=WINDOW - 5) < next_allowed - datetime.now(timezone.utc)
    assert len(launcher) == 1
    assert app.state.discovery.queued == [(launcher[0], "api")]
    # 受理前扫过一遍陈旧 queued 行
    assert len(app.state.discovery.swept) == 1


def test_a_disabled_discovery_is_rejected_without_launching(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(enabled=False)

    response = _start(reviewer)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DISCOVERY_DISABLED"
    assert launcher == []


# ------------------------------------------------------- 运行中 / 陈旧记录


def test_a_live_run_blocks_a_second_trigger(app, reviewer, launcher):
    """运行锁被持有 = 真的在跑。"""

    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="timer", seconds_ago=30, status="running")], locked=True
    )

    response = _start(reviewer)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "RUN_IN_PROGRESS"
    assert launcher == []


def test_a_fresh_running_record_blocks_even_without_the_lock(app, reviewer, launcher):
    """刚写下的 running 行先按在跑处理，避免和正在启动的那一轮抢锁。"""

    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="cli", seconds_ago=5, status="running")], locked=False
    )

    assert _start(reviewer).status_code == 409
    assert launcher == []


def test_a_stale_running_record_does_not_block_recovery(app, reviewer, launcher):
    """进程被杀留下的 running 行：超过宽限期且锁没人持，允许手动重跑。"""

    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="cli", seconds_ago=GRACE + 60, status="running")],
        locked=False,
    )

    assert _start(reviewer).status_code == 202
    assert len(launcher) == 1


def test_an_old_running_record_still_blocks_while_the_lock_is_held(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="cli", seconds_ago=GRACE + 60, status="running")],
        locked=True,
    )

    assert _start(reviewer).status_code == 409
    assert launcher == []


# ------------------------------------------------------------------ 限频


def test_a_second_trigger_inside_the_window_is_rate_limited(app, reviewer, launcher):
    """受理名额已被占：返回剩余秒数，前端据此禁用按钮。"""

    app.state.discovery = StubDiscovery(
        can_claim=False, last_manual=datetime.now(timezone.utc) - timedelta(seconds=60)
    )

    response = _start(reviewer)

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    retry_after = int(response.headers["Retry-After"])
    assert 0 < retry_after <= WINDOW
    assert response.json()["error"]["details"]["retryAfterSeconds"] == retry_after
    assert launcher == []


def test_the_window_only_counts_manual_triggers(app, reviewer, launcher):
    """定时器跑过一轮不影响手动入口——限频只认 claim_manual_trigger 的结果。"""

    app.state.discovery = StubDiscovery(runs=[_run_row(trigger="timer", seconds_ago=10)])

    assert _start(reviewer).status_code == 202
    assert len(launcher) == 1


# ------------------------------------------------------------------ 鉴权


def test_the_csrf_header_is_required(app, reviewer, launcher):
    app.state.discovery = StubDiscovery()
    reviewer.headers.pop("X-CSRF-Token")

    response = _start(reviewer)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CSRF_REQUIRED"
    assert launcher == []


def test_an_enterprise_session_cannot_trigger_discovery(app, client, launcher):
    app.state.discovery = StubDiscovery()

    response = client.post("/api/v1/admin/discovery/runs")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ROLE_FORBIDDEN"
    assert launcher == []


# ------------------------------------------------------------ 启动器本身


def test_the_launcher_points_at_the_repository_root_and_the_api_package(monkeypatch):
    """``parents[3]`` 那次错误会让 PYTHONPATH 指到 ``services/services/api``。"""

    captured: dict = {}

    def fake_popen(args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        return object()

    monkeypatch.setattr(trigger.subprocess, "Popen", fake_popen)

    run_id = uuid4()
    trigger.spawn_forced_run(run_id)

    assert Path(captured["kwargs"]["cwd"]) == trigger.REPO_ROOT
    assert Path(captured["kwargs"]["cwd"]).name != "services"
    assert Path(captured["kwargs"]["env"]["PYTHONPATH"]) == trigger._API_DIR
    assert (Path(captured["kwargs"]["env"]["PYTHONPATH"]) / "app" / "discovery").is_dir()
    assert captured["args"][1:] == [
        "-m",
        "app.discovery",
        "--force",
        "--trigger",
        "api",
        "--run-id",
        str(run_id),
        "--json",
    ]


def test_the_child_process_can_import_the_discovery_package():
    """真的用启动器那组参数跑一次 ``--help``：能起来就说明路径与 PYTHONPATH 都对。"""

    env = {**os.environ, "PYTHONPATH": str(trigger._API_DIR)}
    result = subprocess.run(
        [sys.executable, "-m", "app.discovery", "--help"],
        cwd=str(trigger.REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 0, result.stderr
    assert "政策发现 CLI" in result.stdout


def test_a_failed_launch_returns_the_quota(app, reviewer, launcher):
    """启动器抛错时：归还名额、删掉 queued 行，立刻重试仍可受理（#87 复审 P2）。"""

    discovery = StubDiscovery()
    app.state.discovery = discovery
    boom = {"count": 0}

    def flaky(run_id) -> None:
        boom["count"] += 1
        if boom["count"] == 1:
            raise OSError("spawn failed")

    app.state.discovery_launcher = flaky

    first = _start(reviewer)

    assert first.status_code == 503
    assert first.json()["error"]["code"] == "DEPENDENCY_UNAVAILABLE"
    assert len(discovery.released) == 1
    assert len(discovery.dropped) == 1

    second = _start(reviewer)

    assert second.status_code == 202
    assert second.json()["status"] == "started"
