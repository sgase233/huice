"""批量原子保存：整批成功 / 整批拒绝 / 幂等重放（草稿「一次确认」的接口）。"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

YEAR = {"startDate": "2026-01-01", "endDate": "2026-12-31"}
PASSWORD = "correct-horse-battery-9"


def _item(key: str, value: str, unit: str = "CNY") -> dict:
    return {"key": key, "value": value, "unit": unit, "period": YEAR, "source": "user_input"}


@pytest.fixture
def enterprise(client: TestClient) -> str:
    response = client.post(
        "/api/v1/enterprises",
        json={
            "nameSynthetic": "合成企业乙",
            "period": YEAR,
            "facts": [
                {"key": "region", "value": "440300", "unit": "code", "period": YEAR, "source": "user_input"},
                {"key": "industry", "value": "C39", "unit": "code", "period": YEAR, "source": "user_input"},
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _apply(client: TestClient, enterprise_id: str, items: list[dict], key=None):
    return client.patch(
        f"/api/v1/enterprises/{enterprise_id}/facts",
        json={"items": items},
        headers={"Idempotency-Key": str(key or uuid4())},
    )


def test_a_valid_batch_is_written_atomically(client, enterprise):
    response = _apply(
        client,
        enterprise,
        [_item("rdExpense", "120000.00"), _item("revenue", "3000000.00")],
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["applied"]) == 2
    assert {row["key"] for row in body["applied"]} == {"rdExpense", "revenue"}
    values = {fact["key"]: fact["value"] for fact in body["enterprise"]["facts"]}
    assert values["rdExpense"] == "120000.00"
    assert values["revenue"] == "3000000.00"
    assert response.headers["ETag"].startswith('"')


def test_one_invalid_item_rejects_the_whole_batch(client, enterprise):
    response = _apply(
        client,
        enterprise,
        [_item("rdExpense", "120000.00"), _item("revenue", "-1")],
    )

    assert response.status_code == 422
    details = response.json()["error"]["details"]
    assert details["fieldErrors"][0]["field"].startswith("items[1]")

    # 一个字节都没写：rdExpense 仍是未知
    listing = client.get(f"/api/v1/enterprises/{enterprise}").json()
    values = {fact["key"]: fact["value"] for fact in listing["facts"]}
    assert values.get("rdExpense") is None


def test_the_same_item_twice_is_rejected(client, enterprise):
    response = _apply(client, enterprise, [_item("rdExpense", "1.00"), _item("rdExpense", "2.00")])

    assert response.status_code == 422
    assert "只能出现一次" in response.json()["error"]["details"]["fieldErrors"][0]["message"]


def test_replaying_the_same_key_returns_the_first_result(client, enterprise):
    key = uuid4()
    items = [_item("rdExpense", "120000.00")]

    first = _apply(client, enterprise, items, key=key)
    second = _apply(client, enterprise, items, key=key)

    assert first.status_code == 200 and second.status_code == 200
    assert first.json() == second.json()


def test_reusing_a_key_with_different_content_is_rejected(client, enterprise):
    key = uuid4()
    _apply(client, enterprise, [_item("rdExpense", "120000.00")], key=key)

    response = _apply(client, enterprise, [_item("rdExpense", "999.00")], key=key)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_the_idempotency_key_is_required(client, enterprise):
    response = client.patch(
        f"/api/v1/enterprises/{enterprise}/facts",
        json={"items": [_item("rdExpense", "1.00")]},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "MISSING_IDEMPOTENCY_KEY"
