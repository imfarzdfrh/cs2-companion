"""Committed OpenAPI schema and public route contract stay in sync with FastAPI."""

import json
from pathlib import Path

from app.main import app, capabilities


COMMITTED_SCHEMA = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def test_committed_openapi_matches_running_app():
    committed = json.loads(COMMITTED_SCHEMA.read_text(encoding="utf-8"))
    assert committed == app.openapi()


def test_expected_api_surface_and_public_capabilities_contract():
    paths = set(app.openapi()["paths"])
    assert paths == {
        "/health",
        "/v1/capabilities",
        "/v1/auth/steam",
        "/v1/auth/steam/callback",
        "/v1/me",
        "/v1/me/profile/refresh",
        "/v1/me/inventory",
        "/v1/me/inventory/refresh",
        "/v1/auth/logout",
        "/v1/accounts/faceit",
        "/v1/accounts/steam",
        "/v1/accounts/steam/add",
        "/v1/accounts/steam/{steam_id}",
        "/v1/accounts/steam/{steam_id}/switch",
        "/v1/stats",
        "/v1/snapshots",
        "/v1/matches",
        "/v1/matches/{match_id}",
        "/v1/catalog",
        "/v1/favorites",
        "/v1/favorites/{item_id}",
        "/v1/settings",
        "/v1/notifications",
        "/v1/notifications/{notification_id}/read",
        "/v1/webhooks/faceit",
        "/v1/devices/pairing-challenges",
        "/v1/devices/pair",
        "/v1/devices",
        "/v1/devices/{device_id}/confirm",
        "/v1/devices/{device_id}",
        "/v1/devices/{device_id}/enrollment-status",
        "/v1/devices/refresh",
        "/v1/devices/me",
        "/v1/devices/events",
        "/v1/devices/heartbeat",
        "/v1/devices/presence",
        "/v1/devices/sessions",
        "/v1/match-alerts",
        "/v1/match-alerts/current",
        "/v1/match-alerts/{match_event_id}",
        "/v1/market/capabilities",
        "/v1/market/catalog",
        "/v1/market/items/{skin_key}",
        "/v1/market/items/{skin_key}/sales",
        "/v1/market/prices/batch",
    }
    caps = capabilities()
    assert "demo" not in caps and set(caps) == {
        "steam",
        "faceit",
        "inventory",
        "push",
        "detectorDevices",
        "detectorIngestion",
        "matchCompanion",
    }
