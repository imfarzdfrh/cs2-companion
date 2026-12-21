"""Real-socket Uvicorn test: prove provider secrets and the Steam login
state never reach the server process's own stdout/stderr logs.

TestClient tests cannot cover this because they bypass uvicorn's access
logging and the httpx logger configuration applied at app startup.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parent.parent

STEAM_SECRET = "test-steam-api-key-DO-NOT-LOG"
FACEIT_SECRET = "test-faceit-api-key-DO-NOT-LOG"
WEBHOOK_SECRET = "test-webhook-secret-DO-NOT-LOG"
STATE_SECRET = "test-login-state-DO-NOT-LOG"


def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_uvicorn_serves_and_logs_without_secrets(tmp_path):
    database = tmp_path / "integration.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{database}",
        "STEAM_API_KEY": STEAM_SECRET,
        "FACEIT_API_KEY": FACEIT_SECRET,
        "FACEIT_WEBHOOK_SECRET": WEBHOOK_SECRET,
        "SECURE_COOKIES": "false",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        check=True,
        capture_output=True,
        timeout=120,
    )
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    logs = ""
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                if httpx.get(base + "/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise AssertionError("uvicorn did not become healthy in 30s")
            time.sleep(0.25)

        caps = httpx.get(base + "/v1/capabilities", timeout=5).json()
        assert "demo" not in caps
        assert caps["faceit"] is True

        # Unknown login state: rejected, and the access log must redact it.
        rejected = httpx.get(
            base
            + f"/v1/auth/steam/callback?state={STATE_SECRET}"
            + "&openid.identity=https://steamcommunity.com/openid/id/76561198000000001",
            timeout=5,
            follow_redirects=False,
        )
        assert rejected.status_code == 307
        assert rejected.headers["location"].endswith("/welcome?auth_error=invalid")
        assert STATE_SECRET not in rejected.headers["location"]

        login = httpx.get(
            base + "/v1/auth/steam", timeout=5, follow_redirects=False
        )
        assert login.status_code == 307
        assert "steamcommunity.com/openid" in login.headers["location"]

        assert httpx.get(base + "/v1/me", timeout=5).status_code == 401

        webhook = httpx.post(
            base + "/v1/webhooks/faceit",
            json={},
            headers={"x-faceit-secret": "wrong-guess"},
            timeout=5,
        )
        assert webhook.status_code == 401
    finally:
        proc.terminate()
        try:
            logs, _ = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            logs, _ = proc.communicate(timeout=10)

    for secret in (STEAM_SECRET, FACEIT_SECRET, WEBHOOK_SECRET, STATE_SECRET):
        assert secret not in logs
    assert "/v1/auth/steam/callback?[redacted]" in logs
