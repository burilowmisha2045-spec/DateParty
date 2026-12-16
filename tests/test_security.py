"""Регрессии по security-фиксам: лимиты, webhook secret, magic bytes."""
from __future__ import annotations

import io

from fastapi.testclient import TestClient

from app.config import settings
from app.rate_limit import login_limiter, magic_verify_limiter


def _admin_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/login",
        json={"email": "admin@dateparty.local", "password": "admin123"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_login_rate_limit(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "login_rate_limit_max", 2)
    monkeypatch.setattr(settings, "login_rate_limit_window_seconds", 60)
    login_limiter.reset()

    for _ in range(2):
        response = client.post(
            "/api/auth/login",
            json={"email": "admin@dateparty.local", "password": "wrong"},
        )
        assert response.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"email": "admin@dateparty.local", "password": "admin123"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_magic_code_verify_rate_limit(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "magic_verify_rate_limit_max", 2)
    monkeypatch.setattr(settings, "magic_verify_rate_limit_window_seconds", 60)
    magic_verify_limiter.reset()

    for _ in range(2):
        response = client.post(
            "/api/my/verify-code",
            json={"email": "nobody@example.com", "code": "000000"},
        )
        assert response.status_code in {400, 404}

    blocked = client.post(
        "/api/my/verify-code",
        json={"email": "nobody@example.com", "code": "000000"},
    )
    assert blocked.status_code == 429


def test_telegram_webhook_secret_fails_closed(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "telegram_webhook_require_secret", True)
    monkeypatch.setattr(settings, "telegram_webhook_secret", "")

    missing_config = client.post("/api/telegram/webhook", json={"update_id": 1})
    assert missing_config.status_code == 503

    monkeypatch.setattr(settings, "telegram_webhook_secret", "test-webhook-secret")
    wrong = client.post(
        "/api/telegram/webhook",
        json={"update_id": 1},
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong"},
    )
    assert wrong.status_code == 403

    ok = client.post(
        "/api/telegram/webhook",
        json={"update_id": 1},
        headers={"X-Telegram-Bot-Api-Secret-Token": "test-webhook-secret"},
    )
    assert ok.status_code == 200


def test_security_headers_and_no_store(client: TestClient):
    health = client.get("/health")
    assert health.headers["X-Content-Type-Options"] == "nosniff"
    assert health.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in health.headers["Content-Security-Policy"]

    login = client.post(
        "/api/auth/login",
        json={"email": "admin@dateparty.local", "password": "wrong"},
    )
    assert login.status_code == 401
    assert login.headers["Cache-Control"] == "no-store"


def test_swagger_and_openapi_are_disabled_by_default(client: TestClient):
    # В production/по умолчанию документация не должна быть публичной.
    assert settings.docs_enabled is False
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    root = client.get("/", follow_redirects=False)
    assert root.status_code in {302, 307}
    assert root.headers["location"] == "/health"


def test_upload_rejects_content_extension_mismatch(client: TestClient):
    headers = _admin_headers(client)
    event_id = client.get("/api/admin/events", headers=headers).json()[0]["id"]
    response = client.post(
        "/api/admin/media",
        headers=headers,
        data={"event_id": event_id, "kind": "photo", "caption": "mismatch"},
        files={"file": ("fake.png", io.BytesIO(b"<html>not a png</html>"), "image/png")},
    )
    assert response.status_code == 400
    assert "does not match" in response.json()["detail"]


def test_dangerous_url_schemes_rejected(client: TestClient):
    headers = _admin_headers(client)
    bad_urls = [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "vbscript:msgbox(1)",
        "//evil.example/path",
    ]
    for url in bad_urls:
        contact = client.post(
            "/api/admin/contacts",
            json={"type": "Instagram", "value": "@x", "url": url},
            headers=headers,
        )
        assert contact.status_code == 422, (url, contact.text)

        bulk = client.put(
            "/api/admin/contacts",
            json={"contacts": [{"type": "Email", "value": "x@example.com", "url": url}]},
            headers=headers,
        )
        assert bulk.status_code == 422, (url, bulk.text)

        partner = client.post(
            "/api/admin/partners",
            json={"name": "Evil", "url": url, "logo_url": url},
            headers=headers,
        )
        assert partner.status_code == 422, (url, partner.text)

        recap = client.post(
            "/api/admin/recaps",
            json={"title": "Bad recap", "date": "DEC 2026", "image": url, "video_url": url},
            headers=headers,
        )
        assert recap.status_code == 422, (url, recap.text)

    # Безопасные схемы и локальные пути по-прежнему принимаются.
    allowed_contact = client.post(
        "/api/admin/contacts",
        json={"type": "Email", "value": "x@example.com", "url": "mailto:x@example.com"},
        headers=headers,
    )
    assert allowed_contact.status_code == 201, allowed_contact.text
    allowed_partner = client.post(
        "/api/admin/partners",
        json={"name": "Local", "url": "#", "logo_url": "/uploads/logo.png"},
        headers=headers,
    )
    assert allowed_partner.status_code == 201, allowed_partner.text
    client.delete(f"/api/admin/contacts/{allowed_contact.json()['id']}", headers=headers)
    client.delete(f"/api/admin/partners/{allowed_partner.json()['id']}", headers=headers)
