"""Фікстури pytest для підключення або автозапуску навчального API."""

import os
import threading
import time
import pytest
import requests

from demo_api.server import create_server


BASE_URL = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000")


def _is_server_alive(url):
    try:
        resp = requests.get(f"{url}/api/health", timeout=0.5)
        return resp.status_code == 200
    except requests.exceptions.RequestException:
        return False


@pytest.fixture(scope="session", autouse=True)
def api_server():
    """Використовує запущений сервер або піднімає локальний на час тестів."""
    if _is_server_alive(BASE_URL):
        yield BASE_URL
        return

    server = create_server("127.0.0.1", 8000)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    for _ in range(30):
        if _is_server_alive(BASE_URL):
            break
        time.sleep(0.1)

    yield BASE_URL
    server.shutdown()
    server.server_close()


@pytest.fixture(autouse=True)
def reset_state(api_server):
    """Скидає стан тестових даних перед кожним тестом."""
    resp = requests.post(f"{api_server}/api/test/reset", timeout=3)
    assert resp.status_code == 200
