"""Автоматизовані тести безпеки: автентифікація,
RBAC, IDOR та перевірка витоку конфіденційних даних.
"""

import os
import requests

BASE_URL = os.environ.get(
    "API_BASE_URL", "http://127.0.0.1:8000"
)
TOKEN_A = os.environ.get(
    "TEST_TOKEN_A", "demo-token-user-a"
)
TOKEN_B = os.environ.get(
    "TEST_TOKEN_B", "demo-token-user-b"
)
TOKEN_ADMIN = os.environ.get(
    "TEST_TOKEN_ADMIN", "demo-token-admin"
)
TOKEN_EXPIRED = os.environ.get(
    "TEST_TOKEN_EXPIRED", "demo-token-expired"
)

ORDER_ID_A = 1001
ORDER_ID_B = 1002


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


# --- Завдання 2. Перевірка автентифікації та ролей ---

def test_protected_endpoint_without_token():
    response = requests.get(
        f"{BASE_URL}/api/profile",
        timeout=5,
    )
    assert response.status_code in (401, 403)


def test_protected_endpoint_with_invalid_token():
    response = requests.get(
        f"{BASE_URL}/api/profile",
        headers=_auth("invalid-token-12345"),
        timeout=5,
    )
    assert response.status_code == 401


def test_protected_endpoint_with_expired_token():
    response = requests.get(
        f"{BASE_URL}/api/profile",
        headers=_auth(TOKEN_EXPIRED),
        timeout=5,
    )
    assert response.status_code == 401
    err = response.json().get("error", "").lower()
    assert "expired" in err


def test_protected_endpoint_with_valid_token():
    response = requests.get(
        f"{BASE_URL}/api/profile",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["username"] == "user_a"
    assert data["role"] == "user"


def test_regular_user_cannot_access_admin_endpoint():
    response = requests.get(
        f"{BASE_URL}/api/admin/users",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert response.status_code == 403


def test_admin_can_access_admin_endpoint():
    response = requests.get(
        f"{BASE_URL}/api/admin/users",
        headers=_auth(TOKEN_ADMIN),
        timeout=5,
    )
    assert response.status_code == 200
    assert len(response.json()["users"]) >= 3


# --- Завдання 3. Розмежування прав доступу (IDOR) ---

def test_user_a_can_read_own_order():
    response = requests.get(
        f"{BASE_URL}/api/orders/{ORDER_ID_A}",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert response.status_code == 200
    assert response.json()["owner"] == "user_a"


def test_user_b_can_read_own_order():
    response = requests.get(
        f"{BASE_URL}/api/orders/{ORDER_ID_B}",
        headers=_auth(TOKEN_B),
        timeout=5,
    )
    assert response.status_code == 200
    assert response.json()["owner"] == "user_b"


def test_user_cannot_access_another_users_order():
    response = requests.get(
        f"{BASE_URL}/api/orders/{ORDER_ID_B}",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert response.status_code in (403, 404)


def test_user_cannot_modify_another_users_order():
    response = requests.put(
        f"{BASE_URL}/api/orders/{ORDER_ID_A}",
        headers=_auth(TOKEN_B),
        json={"status": "cancelled", "quantity": 99},
        timeout=5,
    )
    assert response.status_code in (403, 404)

    check = requests.get(
        f"{BASE_URL}/api/orders/{ORDER_ID_A}",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert check.status_code == 200
    assert check.json()["status"] == "created"
    assert check.json()["quantity"] == 1


# --- Завдання 4. Перевірка витоку даних ---

def test_profile_does_not_expose_sensitive_data():
    response = requests.get(
        f"{BASE_URL}/api/profile",
        headers=_auth(TOKEN_A),
        timeout=5,
    )
    assert response.status_code == 200
    data = response.json()
    forbidden = (
        "password",
        "password_hash",
        "secret_key",
        "token",
    )
    for field in forbidden:
        assert field not in data


def test_admin_users_does_not_expose_passwords():
    response = requests.get(
        f"{BASE_URL}/api/admin/users",
        headers=_auth(TOKEN_ADMIN),
        timeout=5,
    )
    assert response.status_code == 200
    for user_record in response.json()["users"]:
        assert "password" not in user_record
        assert "password_hash" not in user_record
        assert "secret_key" not in user_record


def test_login_rate_limiting_returns_429():
    statuses = []
    for _ in range(6):
        resp = requests.post(
            f"{BASE_URL}/api/auth/login",
            headers={"X-Client-Id": "test-rate-client"},
            json={"username": "user_a", "password": "wrong"},
            timeout=5,
        )
        statuses.append(resp.status_code)
    assert statuses[:5] == [401, 401, 401, 401, 401]
    assert statuses[5] == 429
