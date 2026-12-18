"""Автоматизовані тести стійкості до мережевих помилок,
тайм-аутів та повторних запитів.
"""

import os
import pytest
import requests

BASE_URL = os.environ.get(
    "API_BASE_URL", "http://127.0.0.1:8000"
)
TOKEN_A = os.environ.get(
    "TEST_TOKEN_A", "demo-token-user-a"
)


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


# --- Завдання 5. Тайм-аути та некоректні запити ---

def test_request_completes_within_timeout():
    response = requests.get(
        f"{BASE_URL}/api/products",
        timeout=3,
    )
    assert response.status_code < 500
    assert len(response.json()["products"]) >= 1


def test_controlled_slow_endpoint_triggers_timeout():
    with pytest.raises(requests.exceptions.Timeout):
        requests.get(
            f"{BASE_URL}/api/slow?delay=1.5",
            timeout=0.3,
        )


def test_invalid_order_payload_returns_400():
    response = requests.post(
        f"{BASE_URL}/api/orders",
        headers=_auth(TOKEN_A),
        json={"product_id": 1, "quantity": -5},
        timeout=5,
    )
    assert response.status_code == 400


# --- Завдання 6. Повторні запити та помилка 503 ---

def test_repeated_order_does_not_create_duplicates():
    headers = {
        **_auth(TOKEN_A),
        "Idempotency-Key": "idem-order-key-001",
    }
    payload = {"product_id": 3, "quantity": 2}

    first = requests.post(
        f"{BASE_URL}/api/orders",
        headers=headers,
        json=payload,
        timeout=5,
    )
    second = requests.post(
        f"{BASE_URL}/api/orders",
        headers=headers,
        json=payload,
        timeout=5,
    )

    assert first.status_code == 201
    assert second.status_code in (200, 201)
    assert first.json()["id"] == second.json()["id"]
    assert first.json() == second.json()

    orders_resp = requests.get(
        f"{BASE_URL}/api/orders",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    user_orders = orders_resp.json()["orders"]
    created = [
        o["id"] for o in user_orders if o["product_id"] == 3
    ]
    assert len(created) == 1


def test_temporary_503_error_recovered_on_retry():
    max_attempts = 4
    statuses = []
    final_response = None
    url = (
        f"{BASE_URL}/api/unstable"
        "?key=retry_demo&fail_times=2"
    )

    for _ in range(max_attempts):
        resp = requests.get(url, timeout=3)
        statuses.append(resp.status_code)
        if resp.status_code == 200:
            final_response = resp
            break

    assert statuses == [503, 503, 200]
    assert final_response is not None
    assert final_response.json()["status"] == "recovered"
