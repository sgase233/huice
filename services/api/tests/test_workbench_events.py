"""工作台实时事件：hub 语义、阶段埋点与 SSE 首帧（不联网、不连库）。"""

from __future__ import annotations

from queue import Queue
from uuid import uuid4

from fastapi.testclient import TestClient
from starlette.requests import Request

from app.routes.workbench import _stream
from app.workbench.context import bind_operation, owner_key, stage_for_request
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
    hub = WorkbenchHub()
    channel = hub.open_channel("user:one")
    stream = _stream(channel, hub)

    assert next(stream) == "retry: 3000\n\n"
    ready = next(stream)
    assert "event: ready" in ready
    assert str(channel.id) in ready

    stream.close()
    assert hub.channel_for(channel.id, "user:one") is None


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


def test_stage_mapping_covers_import_extract_and_profile():
    def request(method: str, path: str) -> Request:
        return Request({"type": "http", "method": method, "path": path, "headers": [], "app": None})

    assert stage_for_request(request("POST", "/api/v1/admin/policies/import")) == "ingestion"
    assert (
        stage_for_request(request("POST", f"/api/v1/admin/policies/{uuid4()}/extract"))
        == "extraction"
    )
    assert stage_for_request(request("POST", "/api/v1/enterprises")) == "profile"
    assert stage_for_request(request("GET", "/api/v1/enterprises")) is None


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


def test_profile_save_publishes_events_via_middleware(client, app, enterprise_user):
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
