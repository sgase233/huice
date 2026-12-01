"""DISC-09「立即抓取」：受理、三条前置与限频。

这里用替身仓储，不需要数据库：路由只读三样东西——``get_settings()`` 的 enabled、
``latest_run()`` 的最近记录，以及 ``app.state.discovery_launcher``。真正的抓取跑在子进程
里，测试里换成记录器，绝不启动外部进程。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

PASSWORD = "correct-horse-battery-9"
ORIGIN = "http://127.0.0.1:5173"
WINDOW = 600


class StubDiscovery:
    """只实现路由用到的那两个方法；``runs`` 按 start 时间倒序。"""

    def __init__(self, *, enabled: bool = True, runs: list[dict] | None = None) -> None:
        self.enabled = enabled
        self.runs = runs or []

    def get_settings(self) -> dict:
        return {"enabled": self.enabled}

    def latest_run(self, *, trigger: str | None = None) -> dict | None:
        for row in self.runs:
            if trigger is None or row["trigger"] == trigger:
                return row
        return None


def _run_row(*, trigger: str, seconds_ago: float, status: str = "succeeded") -> dict:
    return {
        "id": uuid4(),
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
    calls: list[int] = []

    def record() -> None:
        calls.append(1)

    app.state.discovery_launcher = record
    return calls


def _start(client: TestClient):
    return client.post("/api/v1/admin/discovery/runs")


def test_a_manual_run_is_accepted_and_launched_once(app, reviewer, launcher):
    app.state.discovery = StubDiscovery()

    response = _start(reviewer)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "started"
    assert body["trigger"] == "api"
    next_allowed = datetime.fromisoformat(body["nextAllowedAt"].replace("Z", "+00:00"))
    assert timedelta(seconds=WINDOW - 5) < next_allowed - datetime.now(timezone.utc)
    assert launcher == [1]


def test_a_disabled_discovery_is_rejected_without_launching(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(enabled=False)

    response = _start(reviewer)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "DISCOVERY_DISABLED"
    assert launcher == []


def test_a_running_discovery_blocks_a_second_trigger(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="timer", seconds_ago=30, status="running")]
    )

    response = _start(reviewer)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "RUN_IN_PROGRESS"
    assert launcher == []


def test_a_recent_manual_trigger_is_rate_limited(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="api", seconds_ago=60)]
    )

    response = _start(reviewer)

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    retry_after = int(response.headers["Retry-After"])
    assert 0 < retry_after <= WINDOW
    assert response.json()["error"]["details"]["retryAfterSeconds"] == retry_after
    assert launcher == []


def test_a_manual_trigger_older_than_the_window_is_allowed_again(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(
        runs=[_run_row(trigger="api", seconds_ago=WINDOW + 60)]
    )

    assert _start(reviewer).status_code == 202
    assert launcher == [1]


def test_a_timer_run_does_not_count_towards_the_manual_window(app, reviewer, launcher):
    app.state.discovery = StubDiscovery(runs=[_run_row(trigger="timer", seconds_ago=10)])

    assert _start(reviewer).status_code == 202
    assert launcher == [1]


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
