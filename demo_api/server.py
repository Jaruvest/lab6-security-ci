"""Навчальний REST API інтернет-магазину TechStore для ЛР № 6.

Реалізовано засобами стандартної бібліотеки Python (http.server)
без зовнішніх залежностей для надійного локального запуску та CI/CD.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import threading
import time
from urllib.parse import parse_qs, urlparse


# Тестові облікові записи (тільки для навчального локального середовища)
TEST_USERS = {
    "user_a": {
        "id": 1,
        "username": "user_a",
        "email": "user_a@techstore.local",
        "role": "user",
        "password_hash": "pbkdf2_sha256$demo_hash_user_a",
        "secret_key": "internal_demo_secret_a",
        "token": os.environ.get("TEST_TOKEN_A", "demo-token-user-a"),
    },
    "user_b": {
        "id": 2,
        "username": "user_b",
        "email": "user_b@techstore.local",
        "role": "user",
        "password_hash": "pbkdf2_sha256$demo_hash_user_b",
        "secret_key": "internal_demo_secret_b",
        "token": os.environ.get("TEST_TOKEN_B", "demo-token-user-b"),
    },
    "admin": {
        "id": 3,
        "username": "admin",
        "email": "admin@techstore.local",
        "role": "admin",
        "password_hash": "pbkdf2_sha256$demo_hash_admin",
        "secret_key": "internal_demo_secret_admin",
        "token": os.environ.get("TEST_TOKEN_ADMIN", "demo-token-admin"),
    },
}

EXPIRED_TOKEN = os.environ.get("TEST_TOKEN_EXPIRED", "demo-token-expired")

PRODUCTS = [
    {"id": 1, "name": "Wireless Mouse", "price": 899.0, "in_stock": True},
    {"id": 2, "name": "Mechanical Keyboard", "price": 2499.0, "in_stock": True},
    {"id": 3, "name": "USB-C Hub 7-in-1", "price": 1299.0, "in_stock": True},
]


class StoreState:
    """Потокобезпечний стан навчального API у пам'яті."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.orders = {
                1001: {
                    "id": 1001,
                    "owner": "user_a",
                    "product_id": 1,
                    "item": "Wireless Mouse",
                    "quantity": 1,
                    "total": 899.0,
                    "status": "created",
                },
                1002: {
                    "id": 1002,
                    "owner": "user_b",
                    "product_id": 2,
                    "item": "Mechanical Keyboard",
                    "quantity": 1,
                    "total": 2499.0,
                    "status": "created",
                },
            }
            self.next_order_id = 1003
            self.idempotency_store = {}
            self.unstable_attempts = {}
            self.login_rate_limits = {}


STATE = StoreState()


def _public_user(user):
    """Повертає лише безпечні поля профілю без секретів і паролів."""
    return {
        "id": user["id"],
        "username": user["username"],
        "email": user["email"],
        "role": user["role"],
    }


def _find_user_by_token(token):
    for user in TEST_USERS.values():
        if user["token"] == token:
            return user
    return None


class TechStoreHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        if os.environ.get("API_VERBOSE") == "1":
            super().log_message(format, *args)

    def _send_json(self, status_code, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _authenticate(self):
        auth_header = self.headers.get("Authorization", "")
        if not auth_header.startswith("Bearer "):
            self._send_json(401, {"error": "Authentication required"})
            return None
        token = auth_header[len("Bearer "):].strip()
        if not token:
            self._send_json(401, {"error": "Empty bearer token"})
            return None
        if token == EXPIRED_TOKEN:
            self._send_json(401, {"error": "Token expired"})
            return None
        user = _find_user_by_token(token)
        if not user:
            self._send_json(401, {"error": "Invalid token"})
            return None
        return user

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path == "/api/health":
            self._send_json(200, {"status": "ok"})
            return

        if path == "/api/products":
            self._send_json(200, {"products": PRODUCTS})
            return

        if path == "/api/slow":
            try:
                delay = float(query.get("delay", ["1.5"])[0])
            except ValueError:
                delay = 1.5
            time.sleep(min(max(delay, 0.0), 5.0))
            self._send_json(200, {"status": "completed", "delay": delay})
            return

        if path == "/api/unstable":
            key = query.get("key", ["default"])[0]
            try:
                fail_times = int(query.get("fail_times", ["2"])[0])
            except ValueError:
                fail_times = 2
            with STATE.lock:
                attempt = STATE.unstable_attempts.get(key, 0) + 1
                STATE.unstable_attempts[key] = attempt
            if attempt <= fail_times:
                self._send_json(
                    503,
                    {"error": "Service temporarily unavailable", "attempt": attempt},
                    extra_headers={"Retry-After": "1"},
                )
                return
            self._send_json(200, {"status": "recovered", "attempt": attempt})
            return

        if path == "/api/profile":
            user = self._authenticate()
            if not user:
                return
            self._send_json(200, _public_user(user))
            return

        if path == "/api/admin/users":
            user = self._authenticate()
            if not user:
                return
            if user["role"] != "admin":
                self._send_json(403, {"error": "Administrator role required"})
                return
            users_list = [_public_user(u) for u in TEST_USERS.values()]
            self._send_json(200, {"users": users_list})
            return

        if path == "/api/orders":
            user = self._authenticate()
            if not user:
                return
            with STATE.lock:
                if user["role"] == "admin":
                    result = list(STATE.orders.values())
                else:
                    result = [
                        o for o in STATE.orders.values()
                        if o["owner"] == user["username"]
                    ]
            self._send_json(200, {"orders": result})
            return

        if path.startswith("/api/orders/"):
            user = self._authenticate()
            if not user:
                return
            order_str = path[len("/api/orders/"):]
            if not order_str.isdigit():
                self._send_json(400, {"error": "Invalid order identifier"})
                return
            order_id = int(order_str)
            with STATE.lock:
                order = STATE.orders.get(order_id)
            if not order:
                self._send_json(404, {"error": "Order not found"})
                return
            if user["role"] != "admin" and order["owner"] != user["username"]:
                self._send_json(403, {"error": "Access to foreign order denied"})
                return
            self._send_json(200, order)
            return

        self._send_json(404, {"error": "Endpoint not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/test/reset":
            STATE.reset()
            self._send_json(200, {"status": "reset"})
            return

        if path == "/api/auth/login":
            client_id = self.headers.get("X-Client-Id", self.client_address[0])
            now = time.time()
            with STATE.lock:
                timestamps = [
                    t for t in STATE.login_rate_limits.get(client_id, [])
                    if now - t < 60
                ]
                if len(timestamps) >= 5:
                    STATE.login_rate_limits[client_id] = timestamps
                    self._send_json(
                        429,
                        {"error": "Too many login attempts"},
                        extra_headers={"Retry-After": "60"},
                    )
                    return
                timestamps.append(now)
                STATE.login_rate_limits[client_id] = timestamps

            body = self._read_json_body()
            if body is None or not body.get("username"):
                self._send_json(400, {"error": "Invalid login payload"})
                return
            self._send_json(401, {"error": "Invalid credentials"})
            return

        if path == "/api/orders":
            user = self._authenticate()
            if not user:
                return
            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "Malformed JSON payload"})
                return
            product_id = body.get("product_id")
            quantity = body.get("quantity")
            if not isinstance(product_id, int) or not isinstance(quantity, int) or quantity <= 0:
                self._send_json(400, {"error": "Invalid product_id or quantity"})
                return
            product = next((p for p in PRODUCTS if p["id"] == product_id), None)
            if not product:
                self._send_json(404, {"error": "Product not found"})
                return

            idem_key = self.headers.get("Idempotency-Key")
            with STATE.lock:
                if idem_key:
                    scoped_key = (user["username"], idem_key)
                    if scoped_key in STATE.idempotency_store:
                        existing = STATE.idempotency_store[scoped_key]
                        self._send_json(200, existing)
                        return

                order_id = STATE.next_order_id
                STATE.next_order_id += 1
                order = {
                    "id": order_id,
                    "owner": user["username"],
                    "product_id": product["id"],
                    "item": product["name"],
                    "quantity": quantity,
                    "total": round(product["price"] * quantity, 2),
                    "status": "created",
                }
                STATE.orders[order_id] = order
                if idem_key:
                    STATE.idempotency_store[(user["username"], idem_key)] = order

            self._send_json(201, order)
            return

        self._send_json(404, {"error": "Endpoint not found"})

    def do_PUT(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/orders/"):
            user = self._authenticate()
            if not user:
                return
            order_str = path[len("/api/orders/"):]
            if not order_str.isdigit():
                self._send_json(400, {"error": "Invalid order identifier"})
                return
            order_id = int(order_str)
            body = self._read_json_body()
            if body is None:
                self._send_json(400, {"error": "Malformed JSON payload"})
                return
            with STATE.lock:
                order = STATE.orders.get(order_id)
                if not order:
                    self._send_json(404, {"error": "Order not found"})
                    return
                if user["role"] != "admin" and order["owner"] != user["username"]:
                    self._send_json(403, {"error": "Modification of foreign order denied"})
                    return
                if "status" in body and isinstance(body["status"], str):
                    order["status"] = body["status"]
                if "quantity" in body and isinstance(body["quantity"], int) and body["quantity"] > 0:
                    order["quantity"] = body["quantity"]
                updated = dict(order)
            self._send_json(200, updated)
            return

        self._send_json(404, {"error": "Endpoint not found"})


def create_server(host="127.0.0.1", port=8000):
    ThreadingHTTPServer.allow_reuse_address = True
    return ThreadingHTTPServer((host, port), TechStoreHandler)


if __name__ == "__main__":
    host = os.environ.get("API_HOST", "127.0.0.1")
    port = int(os.environ.get("API_PORT", "8000"))
    server = create_server(host, port)
    print(f"TechStore Demo API running on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
