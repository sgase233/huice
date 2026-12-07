"""工作台实时事件：hub 语义、阶段埋点与 SSE 首帧（不联网、不连库）。"""

from __future__ import annotations

import asyncio
from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.routes.workbench import _stream
from app.workbench.context import bind_operation
from app.workbench.events import WorkbenchHub

from support import published_draft

YEAR = {"startDate": "2026-01-01", "endDate": "2026-12-31"}
AS_OF = "2026-10-23T10:00:00+08:00"


def _drain(channel) -> list[dict]:
    events: list[dict] = []
    while True:
        try:
            events.append(channel.queue.get_nowait())
        except Exception:
            return events


def _headers(channel_id, operation_id) -> dict[str, str]:
    return {
        "X-Workbench-Channel": str(channel_id),
        "X-Operation-Id": str(operation_id),
    }


def test_sequence_is_monotonic_and_scoped_by_operation():
    hub = WorkbenchHub()
    first = uuid4()
    second = uuid4()

    assert [hub.next_sequence(first) for _ in range(3)] == [1, 2, 3]
    assert hub.next_sequence(second) == 1


def test_publish_event_takes_sequence_and_enqueues_under_one_lock():
    from threading import Thread

    hub = WorkbenchHub(queue_size=32)
    channel = hub.open_channel("user:one")
    operation_id = uuid4()

    def emit() -> None:
        hub.publish_event(channel, operation_id, {"operationId": str(operation_id)})

    threads = [Thread(target=emit) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    sequences = sorted(event["sequence"] for event in _drain(channel))
    assert sequences == list(range(1, 13))


def test_touch_keeps_an_idle_channel_alive():
    class Clock:
        now = 0.0

        def __call__(self) -> float:
            return self.now

    clock = Clock()
    hub = WorkbenchHub(channel_ttl=10.0, clock=clock)
    channel = hub.open_channel("user:one")

    clock.now = 9.0
    hub.touch(channel.id)
    clock.now = 18.0
    assert hub.channel_for(channel.id, "user:one") is channel

    clock.now = 29.0
    assert hub.channel_for(channel.id, "user:one") is None


def test_channel_owner_mismatch_is_rejected():
    hub = WorkbenchHub()
    channel = hub.open_channel("user:one")

    assert hub.channel_for(channel.id, "user:one") is channel
    assert hub.channel_for(channel.id, "user:two") is None


def test_publish_drops_oldest_when_the_queue_is_full():
    hub = WorkbenchHub(queue_size=1)
    channel = hub.open_channel("user:one")

    hub.publish(channel, {"sequence": 1})
    hub.publish(channel, {"sequence": 2})

    assert [channel.queue.get_nowait()["sequence"]] == [2]


def test_stream_starts_with_retry_and_ready_then_closes_the_channel():
    async def scenario() -> None:
        hub = WorkbenchHub()
        channel = hub.open_channel("user:one", loop=asyncio.get_running_loop())
        stream = _stream(channel, hub)

        assert await anext(stream) == "retry: 3000\n\n"
        ready = await anext(stream)
        assert "event: ready" in ready
        assert str(channel.id) in ready

        operation_id = uuid4()
        hub.publish_event(channel, operation_id, {"operationId": str(operation_id)})
        agent = await anext(stream)
        assert "event: agent" in agent
        assert str(operation_id) in agent

        await stream.aclose()
        assert hub.channel_for(channel.id, "user:one") is None

    asyncio.run(scenario())


def test_sse_identity_lookup_does_not_block_the_event_loop(monkeypatch):
    import time
    from types import SimpleNamespace

    from app.routes import workbench as workbench_routes

    class Identity:
        user_id = uuid4()
        demo_sid = None

    def slow_identity(request):  # noqa: ANN001
        time.sleep(0.2)
        return Identity()

    monkeypatch.setattr(workbench_routes, "require_public_identity", slow_identity)
    hub = WorkbenchHub()
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(workbench_hub=hub))
    )

    async def scenario() -> float:
        task = asyncio.create_task(
            workbench_routes.subscribe_workbench_agent_events(request)
        )
        started = asyncio.get_running_loop().time()
        await asyncio.sleep(0.05)
        elapsed = asyncio.get_running_loop().time() - started
        await task
        return elapsed

    # 同步身份查询走线程池：0.05s 的 sleep 能在查询完成前返回；若阻塞事件循环则会接近 0.2s。
    assert asyncio.run(scenario()) < 0.15


def test_sse_requires_identity(anon_client: TestClient):
    response = anon_client.get("/api/v1/workbench/agent-events")

    assert response.status_code == 401


def test_bind_operation_ignores_missing_or_foreign_headers(app):
    channel = app.state.workbench_hub.open_channel("user:not-this-one")
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/assessment-runs",
        "headers": [
            (b"x-workbench-channel", str(channel.id).encode()),
            (b"x-operation-id", str(uuid4()).encode()),
        ],
        "app": app,
        "state": {},
    }
    request = Request(scope)
    identity = type("Identity", (), {"user_id": uuid4(), "demo_sid": None})()

    assert bind_operation(request, identity) is None


def test_workbench_headers_are_documented_on_business_operations(app):
    schema = app.openapi()
    expected = {
        ("post", "/api/v1/assessment-runs"),
        ("post", "/api/v1/admin/policies/import"),
        ("post", "/api/v1/admin/policies/{policyId}/extract"),
        ("post", "/api/v1/enterprises"),
        ("patch", "/api/v1/enterprises/{enterpriseId}/facts/{factKey}"),
    }
    for method, path in expected:
        names = {
            parameter["name"]
            for parameter in schema["paths"][path][method].get("parameters", [])
        }
        assert {"X-Workbench-Channel", "X-Operation-Id"} <= names, (method, path)


def test_cors_preflight_allows_the_two_workbench_headers(anon_client: TestClient):
    response = anon_client.options(
        "/api/v1/assessment-runs",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "X-Workbench-Channel,X-Operation-Id",
        },
    )

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-workbench-channel" in allowed
    assert "x-operation-id" in allowed


def test_an_evaluation_exception_emits_a_stage_failed_event(monkeypatch):
    from datetime import date
    from types import SimpleNamespace

    from app.agents import orchestrator
    from app.agents.contracts import AgentContext
    from app.schemas import AssessmentInput

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def fail(self, error_category):  # noqa: ANN001
            pass

    class Repository:
        def get_enterprise(self, enterprise_id):
            return SimpleNamespace(id=enterprise_id, facts=[], fact_version="f" * 64)

        def begin_run(self, header):
            return Session()

        def published_policy_snapshots(self, policy_ids):
            return [SimpleNamespace(id=uuid4(), version="v1")]

    class Recorder:
        def __init__(self):
            self.events = []

        def emit(self, stage, state, **fields):
            self.events.append((stage, state, fields))

    def boom(**_kwargs):
        raise RuntimeError("rule engine failed")

    monkeypatch.setattr(orchestrator, "_evaluate_all", boom)
    request = AssessmentInput.model_validate(
        {
            "enterpriseId": str(uuid4()),
            "policyIds": [str(uuid4())],
            "asOf": "2026-10-23T10:00:00+08:00",
            "period": YEAR,
        }
    )
    context = AgentContext(
        trace_id="trace",
        as_of=request.as_of,
        period=(date(2026, 1, 1), date(2026, 12, 31)),
    )
    recorder = Recorder()

    try:
        orchestrator.assess(
            request=request,
            context=context,
            repository=Repository(),
            llm=None,
            workbench=recorder,
        )
    except RuntimeError:
        pass
    else:  # pragma: no cover - 上面的 boom 必须抛出
        raise AssertionError("expected RuntimeError")

    stages = [(stage, state) for stage, state, _fields in recorder.events]
    assert ("profile", "started") in stages
    assert ("profile", "completed") in stages
    assert ("evaluation", "started") in stages
    assert ("evaluation", "failed") in stages


def test_workbench_headers_do_not_change_an_invalid_session_response(app):
    client = TestClient(app)
    client.cookies.set("huice_session", "invalid-session-token", path="/api")

    response = client.post(
        "/api/v1/enterprises",
        headers=_headers(uuid4(), uuid4()),
        json={
            "nameSynthetic": "无效会话企业",
            "period": YEAR,
            "facts": [
                {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "industry", "value": "F51", "unit": "code", "period": YEAR, "source": "user_input"},
            ],
        },
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] in {"UNAUTHENTICATED", "SESSION_INVALID"}


def test_workbench_headers_do_not_bypass_the_restricted_gate():
    from app.config import Settings
    from app.main import create_app
    from support import ADMIN_TOKEN, DEMO_SESSION_SECRET

    application = create_app(
        Settings(
            app_env="demo",
            demo_access_mode="restricted",
            database_url="postgresql://huice:huice@127.0.0.1:5432/huice_test",
            admin_token=ADMIN_TOKEN,
            demo_session_secret=DEMO_SESSION_SECRET,
            object_store_mode="local",
            local_object_dir=".local-objects-test",
        )
    )
    client = TestClient(application)

    response = client.post(
        "/api/v1/enterprises",
        headers=_headers(uuid4(), uuid4()),
        json={"nameSynthetic": "门禁企业", "period": YEAR, "facts": []},
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "DEMO_SESSION_REQUIRED"


def test_analysis_publishes_ordered_stage_events(client, app, repository, enterprise_user):
    policy = published_draft(expressions=[
        {
            "op": "compare",
            "factKey": "taxableIncome",
            "period": "assessment",
            "comparator": "gte",
            "value": "3000000.00",
            "unit": "CNY",
        }
    ])
    repository.drafts.append(policy)
    enterprise = client.post(
        "/api/v1/enterprises",
        json={
            "nameSynthetic": "事件企业",
            "period": YEAR,
            "facts": [
                {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "industry", "value": "F51", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "taxableIncome", "value": "5000000.00", "unit": "CNY", "period": YEAR, "source": "user_input"},
            ],
        },
    ).json()
    channel = app.state.workbench_hub.open_channel(f"user:{enterprise_user['id']}")
    operation_id = uuid4()

    response = client.post(
        "/api/v1/assessment-runs",
        headers=_headers(channel.id, operation_id),
        json={
            "enterpriseId": enterprise["id"],
            "policyIds": [str(policy.id)],
            "asOf": AS_OF,
            "period": YEAR,
        },
    )

    assert response.status_code == 200, response.text
    events = _drain(channel)
    assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert {event["operationId"] for event in events} == {str(operation_id)}
    stages = [(event["stage"], event["state"]) for event in events]
    assert stages[0] == ("operation", "started")
    assert ("profile", "completed") in stages
    assert ("evaluation", "completed") in stages
    explanation = [event for event in events if event["stage"] == "explanation"]
    assert [(event["state"], event["index"], event["total"]) for event in explanation] == [
        ("started", 1, 1),
        ("completed", 1, 1),
    ]
    assert explanation[0]["policyId"] == str(policy.id)
    assert stages[-1] == ("operation", "completed")


def test_explanation_failure_is_reported_as_degraded(client, app, repository, enterprise_user):
    from app.errors import ApiProblem

    class FailingLlm:
        mode = "deepseek"
        model_name = "deepseek-fake"

        def complete(self, *, system, user, max_tokens):
            raise ApiProblem(503, "DEPENDENCY_UNAVAILABLE", "模型暂不可用。", {"usageUnknown": True})

    policy = published_draft(expressions=[
        {
            "op": "compare",
            "factKey": "taxableIncome",
            "period": "assessment",
            "comparator": "gte",
            "value": "3000000.00",
            "unit": "CNY",
        }
    ])
    repository.drafts.append(policy)
    enterprise = client.post(
        "/api/v1/enterprises",
        json={
            "nameSynthetic": "降级企业",
            "period": YEAR,
            "facts": [
                {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "industry", "value": "F51", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "taxableIncome", "value": "5000000.00", "unit": "CNY", "period": YEAR, "source": "user_input"},
            ],
        },
    ).json()
    app.state.llm = FailingLlm()
    channel = app.state.workbench_hub.open_channel(f"user:{enterprise_user['id']}")

    response = client.post(
        "/api/v1/assessment-runs",
        headers=_headers(channel.id, uuid4()),
        json={
            "enterpriseId": enterprise["id"],
            "policyIds": [str(policy.id)],
            "asOf": AS_OF,
            "period": YEAR,
        },
    )

    assert response.status_code == 200, response.text
    stages = [(event["stage"], event["state"]) for event in _drain(channel)]
    assert ("explanation", "degraded") in stages
    assert stages[-1] == ("operation", "completed")


def test_profile_save_publishes_events_via_decorator(client, app, enterprise_user):
    channel = app.state.workbench_hub.open_channel(f"user:{enterprise_user['id']}")
    operation_id = uuid4()

    response = client.post(
        "/api/v1/enterprises",
        headers=_headers(channel.id, operation_id),
        json={
            "nameSynthetic": "保存事件企业",
            "period": YEAR,
            "facts": [
                {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "industry", "value": "F51", "unit": "code", "period": YEAR, "source": "user_input"},
            ],
        },
    )

    assert response.status_code == 201, response.text
    stages = [(event["stage"], event["state"]) for event in _drain(channel)]
    assert stages == [("profile", "started"), ("profile", "completed")]
