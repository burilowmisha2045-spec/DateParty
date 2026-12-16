"""Тесты Этапа 4: AI-консьерж события (LLM-путь + детерминированный fallback + rate limit)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import llm as llm_module
from app.config import settings


def first_event(client: TestClient) -> dict:
    response = client.get("/api/events")
    assert response.status_code == 200
    events = response.json()
    assert events
    return events[0]


def test_concierge_rules_fallback(client: TestClient):
    # В тестах LLM_API_KEY пуст → отвечают локальные правила по данным события.
    event = first_event(client)
    assert event["description"]

    dress = client.post(
        "/api/ai/concierge", json={"event_id": event["id"], "question": "Что надеть на вечеринку?"}
    )
    assert dress.status_code == 200, dress.text
    body = dress.json()
    assert body["source"] == "rules" and body["model"] is None
    assert body["answer"]

    price = client.post(
        "/api/ai/concierge", json={"event_id": event["id"], "question": "Сколько стоит билет и какие тарифы?"}
    )
    assert price.status_code == 200, price.text
    answer = price.json()["answer"]
    assert price.json()["source"] == "rules"
    first_type = event["ticket_types"][0]
    assert first_type["name"] in answer
    assert "₽" in answer or "бесплатно" in answer

    place = client.post("/api/ai/concierge", json={"event_id": event["id"], "question": "Где находится вход?"})
    assert place.status_code == 200
    assert event["place"] in place.json()["answer"] or (event.get("address") or "") in place.json()["answer"]

    tg = client.post(
        "/api/ai/concierge", json={"event_id": event["id"], "question": "Как получить билет в Telegram?"}
    )
    assert tg.status_code == 200
    assert "my.html" in tg.json()["answer"]


def test_concierge_validation_and_404(client: TestClient):
    event = first_event(client)
    too_short = client.post("/api/ai/concierge", json={"event_id": event["id"], "question": "?"})
    assert too_short.status_code == 422
    bad_event = client.post(
        "/api/ai/concierge",
        json={"event_id": "00000000-0000-0000-0000-000000000000", "question": "Что надеть?"},
    )
    assert bad_event.status_code == 404


def test_concierge_uses_llm_when_configured(client: TestClient, monkeypatch):
    event = first_event(client)
    captured: dict = {}

    def fake_chat(messages):
        captured["messages"] = messages
        return "Приходите в удобной одежде — главное настроение Date Party!"

    monkeypatch.setattr(settings, "llm_api_key", "sk-test-key")
    monkeypatch.setattr(settings, "llm_api_base", "https://api.openai.com/v1")
    monkeypatch.setattr(settings, "llm_model", "test-model")
    monkeypatch.setattr(llm_module, "_chat", fake_chat)
    assert settings.llm_configured is True

    response = client.post(
        "/api/ai/concierge", json={"event_id": event["id"], "question": "Что надеть?"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "llm" and body["model"] == "test-model"
    assert "настроение Date Party" in body["answer"]

    # В промпт попал только компактный контекст события + вопрос, без истории чата.
    messages = captured["messages"]
    assert [m["role"] for m in messages] == ["system", "user"]
    assert event["title"] in messages[1]["content"]
    assert "Что надеть?" in messages[1]["content"]
    assert len(messages[1]["content"]) < 1500


def test_concierge_falls_back_when_llm_fails(client: TestClient, monkeypatch):
    event = first_event(client)
    monkeypatch.setattr(settings, "llm_api_key", "sk-test-key")
    monkeypatch.setattr(llm_module, "_chat", lambda messages: None)

    response = client.post(
        "/api/ai/concierge", json={"event_id": event["id"], "question": "Когда начало?"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "rules"
    assert event["date_label"] in body["answer"]


def test_concierge_rate_limit(client: TestClient, monkeypatch):
    event = first_event(client)
    monkeypatch.setattr(settings, "ai_rate_limit_max", 2)
    monkeypatch.setattr(settings, "ai_rate_limit_window_seconds", 60)

    payload = {"event_id": event["id"], "question": "Что надеть?"}
    assert client.post("/api/ai/concierge", json=payload).status_code == 200
    assert client.post("/api/ai/concierge", json=payload).status_code == 200
    limited = client.post("/api/ai/concierge", json=payload)
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1
