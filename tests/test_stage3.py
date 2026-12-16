"""Тесты Этапа 3: типы билетов и лимит мест, промокоды, «Мои билеты» (magic-link),
.ics, OG-карточка, Telegram (webhook/уведомления/напоминания), branded QR."""
from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.config import settings


@pytest.fixture(autouse=True)
def _relax_limits(monkeypatch):
    # В этих тестах много покупок с одного IP — отключаем rate limit (он проверен в test_stage2).
    monkeypatch.setattr(settings, "rate_limit_tickets_max", 0)
    monkeypatch.setattr(settings, "magic_rate_limit_max", 0)


def login(client: TestClient, email: str = "admin@dateparty.local", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def my_headers(client: TestClient, email: str) -> dict[str, str]:
    """Подтвердить владение email через magic-код и получить токен «Мои билеты»."""
    requested = client.post("/api/my/request-code", json={"email": email})
    assert requested.status_code == 200, requested.text
    code = requested.json()["dev_code"]
    assert code, "dev_code должен быть включён в тестовом окружении"
    verified = client.post("/api/my/verify-code", json={"email": email, "code": code})
    assert verified.status_code == 200, verified.text
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


def first_event(client: TestClient) -> dict:
    return client.get("/api/events").json()[0]


def buy(client: TestClient, event: dict, email: str, ticket_type_id: str | None = None, **extra):
    payload = {"event_id": event["id"], "email": email, "participants": ["Guest"], **extra}
    if ticket_type_id is not None:
        payload["ticket_type_id"] = ticket_type_id
    return client.post("/api/tickets", json=payload)


_OPEN_DB_GENERATORS = []


def current_db():
    """Сессия тестовой БД (из override_get_db). После использования вызывайте db.close()."""
    from app.db import get_db
    from app.main import app

    generator = app.dependency_overrides[get_db]()
    _OPEN_DB_GENERATORS.append(generator)
    return next(generator)


# ---------- Типы билетов, лимит мест, остаток на карточке ----------


def test_ticket_types_and_capacity(client: TestClient):
    owner = login(client)
    created = client.post(
        "/api/admin/events", json={"title": "LIMITED EVENT", "capacity": 3, "price": 500}, headers=owner
    )
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["capacity"] == 3
    assert event["remaining"] == 3
    assert event["ticket_types"] == []
    event_id = event["id"]

    early = client.post(
        "/api/admin/ticket-types",
        json={"event_id": event_id, "name": "Early bird", "price": 800, "quantity": 2, "sort_order": 0},
        headers=owner,
    )
    assert early.status_code == 201, early.text
    early_type = early.json()
    assert early_type["price"] == 800 and early_type["quantity"] == 2 and early_type["remaining"] == 2
    free = client.post(
        "/api/admin/ticket-types",
        json={"event_id": event_id, "name": "Free entry", "price": 0, "quantity": 5, "sort_order": 1},
        headers=owner,
    )
    assert free.status_code == 201, free.text
    free_type = free.json()
    assert free_type["price"] == 0

    # На карточке события видны типы и остаток мест
    public = client.get(f"/api/events/{event_id}").json()
    assert public["capacity"] == 3 and public["remaining"] == 3 and public["sold"] == 0
    assert [t["name"] for t in public["ticket_types"]] == ["Early bird", "Free entry"]

    # Без типа билета купить нельзя, если у события есть активные типы
    no_type = client.post("/api/tickets", json={"event_id": event_id, "email": "a@example.com"})
    assert no_type.status_code == 400
    assert "тип билета" in no_type.json()["detail"].lower()

    # Early bird: ровно 2 билета по 800
    t1 = buy(client, public, "a@example.com", early_type["id"])
    assert t1.status_code == 201, t1.text
    assert t1.json()["price"] == 800
    assert t1.json()["ticket_type_name"] == "Early bird"
    t2 = buy(client, public, "b@example.com", early_type["id"])
    assert t2.status_code == 201, t2.text
    third = buy(client, public, "c@example.com", early_type["id"])
    assert third.status_code == 409
    assert "закончились" in third.json()["detail"].lower()

    # Free entry: цена 0, лимит типа 5, но общий лимит события 3
    t3 = buy(client, public, "c@example.com", free_type["id"])
    assert t3.status_code == 201, t3.text
    assert t3.json()["price"] == 0
    full = buy(client, public, "d@example.com", free_type["id"])
    assert full.status_code == 409
    assert "места" in full.json()["detail"].lower()

    # Остаток на карточке: 3 продано, 0 осталось
    public = client.get(f"/api/events/{event_id}").json()
    assert public["sold"] == 3 and public["remaining"] == 0
    types = {t["name"]: t for t in public["ticket_types"]}
    assert types["Early bird"]["remaining"] == 0 and types["Early bird"]["sold"] == 2
    assert types["Free entry"]["remaining"] == 4 and types["Free entry"]["sold"] == 1

    # Отмена освобождает место
    assert client.post(f"/api/admin/tickets/{t1.json()['code']}/cancel", headers=owner).status_code == 200
    public = client.get(f"/api/events/{event_id}").json()
    assert public["remaining"] == 1
    types = {t["name"]: t for t in public["ticket_types"]}
    assert types["Early bird"]["remaining"] == 1

    # Публичный повтор после отмены не отдаёт билет и не восстанавливает его без владельца email.
    restored = buy(client, public, "a@example.com", free_type["id"])
    assert restored.status_code == 409, restored.text
    assert t1.json()["code"] not in restored.text
    assert client.get(f"/api/events/{event_id}").json()["remaining"] == 1

    # Редактирование и удаление типа билета (manager тоже может)
    manager = login(client, "manager@dateparty.local", "manager123")
    renamed = client.put(
        f"/api/admin/ticket-types/{early_type['id']}", json={"name": "Early Bird 2", "price": 900}, headers=manager
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Early Bird 2" and renamed.json()["price"] == 900
    assert client.delete(f"/api/admin/ticket-types/{early_type['id']}", headers=manager).status_code == 204
    # Проданные билеты сохраняют снимок названия типа
    tickets = client.get(f"/api/admin/tickets?q=b@example.com", headers=owner).json()
    assert tickets[0]["ticket_type_name"] == "Early bird"
    assert tickets[0]["ticket_type_id"] is None


def test_capacity_validation(client: TestClient):
    owner = login(client)
    created = client.post("/api/admin/events", json={"title": "ZERO SEATS", "capacity": 0}, headers=owner)
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["remaining"] == 0
    resp = client.post("/api/tickets", json={"event_id": event["id"], "email": "z@example.com"})
    assert resp.status_code == 409


# ---------- Промокоды ----------


def test_promo_codes_percent_fixed_limits(client: TestClient):
    owner = login(client)
    manager = login(client, "manager@dateparty.local", "manager123")
    created = client.post(
        "/api/admin/events", json={"title": "PROMO EVENT", "price": 1000, "capacity": 10}, headers=owner
    )
    event = created.json()
    event_id = event["id"]
    paid = client.post(
        "/api/admin/ticket-types", json={"event_id": event_id, "name": "Standard", "price": 1000}, headers=owner
    ).json()
    free = client.post(
        "/api/admin/ticket-types", json={"event_id": event_id, "name": "Free", "price": 0, "quantity": 3}, headers=owner
    ).json()

    # manager может управлять промокодами (как и событиями/билетами)
    promo_resp = client.post(
        "/api/admin/promo-codes",
        json={"event_id": event_id, "code": "  spring25 ", "discount_type": "percent", "value": 25, "max_uses": 1},
        headers=manager,
    )
    assert promo_resp.status_code == 201, promo_resp.text
    promo = promo_resp.json()
    assert promo["code"] == "SPRING25" and promo["used_count"] == 0

    # дубль кода у события — 409; >100% — 400
    dup = client.post(
        "/api/admin/promo-codes",
        json={"event_id": event_id, "code": "spring25", "discount_type": "percent", "value": 10},
        headers=owner,
    )
    assert dup.status_code == 409
    bad = client.post(
        "/api/admin/promo-codes",
        json={"event_id": event_id, "code": "BAD", "discount_type": "percent", "value": 150},
        headers=owner,
    )
    assert bad.status_code == 400

    # Публичная проверка промокода
    valid = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event_id, "code": "spring25", "ticket_type_id": paid["id"]},
    ).json()
    assert valid["valid"] is True
    assert valid["base_price"] == 1000 and valid["discount"] == 250 and valid["final_price"] == 750
    unknown = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event_id, "code": "NOPE", "ticket_type_id": paid["id"]},
    ).json()
    assert unknown["valid"] is False and "не найден" in unknown["message"].lower()
    # На бесплатный билет скидка не уходит в минус
    free_quote = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event_id, "code": "SPRING25", "ticket_type_id": free["id"]},
    ).json()
    assert free_quote["valid"] is True and free_quote["final_price"] == 0 and free_quote["discount"] == 0

    # Покупка со скидкой
    bought = buy(client, event, "promo1@example.com", paid["id"], promo_code="spring25")
    assert bought.status_code == 201, bought.text
    ticket = bought.json()
    assert ticket["price"] == 750 and ticket["discount"] == 250 and ticket["promo_code"] == "SPRING25"
    promos = client.get(f"/api/admin/promo-codes?event_id={event_id}", headers=owner).json()
    assert promos[0]["used_count"] == 1

    # max_uses=1 исчерпан → 400
    second = buy(client, event, "promo2@example.com", paid["id"], promo_code="SPRING25")
    assert second.status_code == 400
    assert "лимит" in second.json()["detail"].lower()
    assert buy(client, event, "promo2@example.com", paid["id"]).status_code == 201  # без промокода можно

    # Фиксированная скидка
    fixed = client.post(
        "/api/admin/promo-codes",
        json={"event_id": event_id, "code": "MINUS300", "discount_type": "fixed", "value": 300},
        headers=owner,
    ).json()
    fixed_quote = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event_id, "code": "MINUS300", "ticket_type_id": paid["id"]},
    ).json()
    assert fixed_quote["valid"] is True and fixed_quote["final_price"] == 700 and fixed_quote["discount"] == 300
    fixed_buy = buy(client, event, "promo3@example.com", paid["id"], promo_code="MINUS300")
    assert fixed_buy.status_code == 201 and fixed_buy.json()["price"] == 700

    # Просроченный и выключенный промокоды
    expired = client.post(
        "/api/admin/promo-codes",
        json={
            "event_id": event_id,
            "code": "OLD",
            "discount_type": "percent",
            "value": 10,
            "valid_until": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        },
        headers=owner,
    )
    assert expired.status_code == 201, expired.text
    expired_buy = buy(client, event, "promo4@example.com", paid["id"], promo_code="OLD")
    assert expired_buy.status_code == 400 and "истёк" in expired_buy.json()["detail"].lower()

    assert client.put(f"/api/admin/promo-codes/{fixed['id']}", json={"is_active": False}, headers=owner).status_code == 200
    off = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event_id, "code": "MINUS300", "ticket_type_id": paid["id"]},
    ).json()
    assert off["valid"] is False and "неактивен" in off["message"].lower()

    # Удаление промокода
    assert client.delete(f"/api/admin/promo-codes/{promo['id']}", headers=owner).status_code == 204
    assert client.delete(f"/api/admin/promo-codes/{promo['id']}", headers=owner).status_code == 404


# ---------- «Мои билеты» (magic-link по email) ----------


def test_my_tickets_magic_link_flow(client: TestClient, monkeypatch):
    owner = login(client)
    event = first_event(client)
    ticket_type_id = event["ticket_types"][0]["id"]
    bought = buy(client, event, "Me@Example.com", ticket_type_id)
    assert bought.status_code == 201, bought.text
    ticket = bought.json()

    # Для email без билетов код не создаётся, ответ не раскрывает наличие билетов
    nobody = client.post("/api/my/request-code", json={"email": "nobody@example.com"})
    assert nobody.status_code == 200
    assert nobody.json()["dev_code"] is None

    # В dev-режиме (SMTP не настроен) код возвращается в ответе
    req = client.post("/api/my/request-code", json={"email": "me@example.com"})
    assert req.status_code == 200, req.text
    code = req.json()["dev_code"]
    assert code is not None and len(code) == 6 and code.isdigit()

    # Новый запрос гасит старый код
    req2 = client.post("/api/my/request-code", json={"email": "me@example.com"})
    code2 = req2.json()["dev_code"]
    assert code2 is not None
    stale = client.post("/api/my/verify-code", json={"email": "me@example.com", "code": code})
    if code != code2:
        assert stale.status_code == 400

    wrong = client.post("/api/my/verify-code", json={"email": "me@example.com", "code": "000000"})
    assert wrong.status_code == 400
    verified = client.post("/api/my/verify-code", json={"email": "ME@example.com", "code": code2})
    assert verified.status_code == 200, verified.text
    token = verified.json()["access_token"]
    assert verified.json()["email"] == "me@example.com"

    # Код одноразовый
    reuse = client.post("/api/my/verify-code", json={"email": "me@example.com", "code": code2})
    assert reuse.status_code == 400

    # Свои билеты с QR и ссылкой на календарь
    my = client.get("/api/my/tickets", headers={"Authorization": f"Bearer {token}"})
    assert my.status_code == 200, my.text
    items = my.json()
    assert len(items) == 1
    item = items[0]
    assert item["code"] == ticket["code"]
    assert item["event_title"] == event["title"]
    assert item["ticket_type_name"] == event["ticket_types"][0]["name"]
    assert item["qr_data_url"].startswith("data:image/png;base64,")
    assert item["calendar_url"] == f"/api/tickets/{ticket['qr_payload']}/calendar.ics"

    # Чужой email не видит билетов, токены разделены
    other_req = client.post("/api/my/request-code", json={"email": "other@example.com"})
    assert other_req.json()["dev_code"] is None
    assert client.get("/api/my/tickets", headers=owner).status_code == 401  # админ-токен не подходит
    assert client.get("/api/admin/events", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.get("/api/my/tickets").status_code == 401

    # Просроченный код
    monkeypatch.setattr(settings, "magic_code_ttl_minutes", -1)
    expired_req = client.post("/api/my/request-code", json={"email": "me@example.com"})
    expired_verify = client.post(
        "/api/my/verify-code", json={"email": "me@example.com", "code": expired_req.json()["dev_code"]}
    )
    assert expired_verify.status_code == 400


def test_magic_link_rate_limit(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "magic_rate_limit_max", 2)
    monkeypatch.setattr(settings, "magic_rate_limit_window_seconds", 60)
    from app.rate_limit import magic_limiter

    magic_limiter.reset()
    event = first_event(client)
    assert buy(client, event, "rl-magic@example.com").status_code == 400  # без типа билета
    assert buy(client, event, "rl-magic@example.com", event["ticket_types"][0]["id"]).status_code == 201
    for _ in range(2):
        assert client.post("/api/my/request-code", json={"email": "rl-magic@example.com"}).status_code == 200
    blocked = client.post("/api/my/request-code", json={"email": "rl-magic@example.com"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


# ---------- .ics «Добавить в календарь» ----------


def test_calendar_ics(client: TestClient):
    owner = login(client)
    event = first_event(client)  # DATE PARTY, 19.12.2026 22:00
    bought = buy(client, event, "ics@example.com", event["ticket_types"][0]["id"]).json()

    resp = client.get(f"/api/tickets/{bought['qr_payload']}/calendar.ics")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/calendar")
    assert "attachment" not in resp.headers["content-disposition"]
    text = resp.content.decode("utf-8")
    assert text.startswith("BEGIN:VCALENDAR")
    assert "BEGIN:VEVENT" in text and "END:VEVENT" in text
    assert "SUMMARY:DATE PARTY" in text
    assert "DTSTART:20261219T220000" in text
    assert "DTEND:20261220T010000" in text  # +3 часа (уже следующий день)
    assert f"UID:{bought['id']}@dateparty" in text
    assert "LOCATION:" in text and "Вагонка" in text or "ВАГОНКА" in text
    assert f"{bought['code']}" in text
    assert "BEGIN:VALARM" in text

    # Короткий код из БД и сырой UUID без подписи не дают скачать .ics с участниками.
    assert client.get(f"/api/tickets/{bought['code']}/calendar.ics").status_code == 404
    assert client.get(f"/api/tickets/{bought['qr_payload'].split('.', 1)[0]}/calendar.ics").status_code == 404
    assert client.get("/api/tickets/UNKNOWN999/calendar.ics").status_code == 404

    # Событие без даты → 404
    no_date = client.post("/api/admin/events", json={"title": "NO DATE", "price": 0}, headers=owner).json()
    t = client.post("/api/tickets", json={"event_id": no_date["id"], "email": "nodate@example.com"}).json()
    assert client.get(f"/api/tickets/{t['qr_payload']}/calendar.ics").status_code == 404


# ---------- OG-карточка и «пригласить друга» ----------


def test_og_card_and_svg(client: TestClient):
    event = first_event(client)
    page = client.get(f"/og/event/{event['id']}")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    html = page.text
    assert f'property="og:title" content="{event["title"]}"' in html
    assert f'property="og:url"' in html and f"/og/event/{event['id']}" in html
    assert "og:description" in html and "og:image" in html
    assert f"/og/event/{event['id']}/card.svg" in html
    assert "twitter:card" in html
    assert f"event.html?id={event['id']}" in html

    svg = client.get(f"/og/event/{event['id']}/card.svg")
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in svg.text and event["title"] in svg.text
    assert "#e10600" in svg.text  # палитра события
    assert "от 800" in svg.text or "от 0" in svg.text

    assert client.get("/og/event/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/og/event/00000000-0000-0000-0000-000000000000/card.svg").status_code == 404


# ---------- Branded QR ----------


def test_branded_qr_uses_event_accent(client: TestClient):
    from PIL import Image

    event = first_event(client)  # accent #e10600
    bought = buy(client, event, "brand@example.com", event["ticket_types"][0]["id"])
    assert bought.status_code == 201, bought.text
    ticket = bought.json()

    raw = base64.b64decode(ticket["qr_data_url"].split(",", 1)[1])
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    colors = img.getcolors(maxcolors=1_000_000) or []
    reds = [rgb for _, rgb in colors if rgb[0] > 150 and rgb[1] < 80 and rgb[2] < 80]
    assert reds, "QR должен быть окрашен в акцент события (#e10600)"

    from app import qr_store

    path = qr_store.qr_path(ticket["code"])
    assert path is not None and path.is_file()
    file_img = Image.open(path).convert("RGB")
    file_colors = file_img.getcolors(maxcolors=1_000_000) or []
    assert any(rgb[0] > 150 and rgb[1] < 80 and rgb[2] < 80 for _, rgb in file_colors)


# ---------- Telegram: привязка, webhook, уведомление с билетом ----------


def test_telegram_link_webhook_and_ticket_notification(client: TestClient):
    event = first_event(client)
    bought = buy(client, event, "tg@example.com", event["ticket_types"][0]["id"])
    assert bought.status_code == 201, bought.text
    code = bought.json()["code"]

    # Без подтверждённой сессии «Мои билеты» привязка невозможна.
    unauth = client.post("/api/telegram/link-code", json={"email": "tg@example.com"})
    assert unauth.status_code == 401, unauth.text
    link_resp = client.post(
        "/api/telegram/link-code",
        json={"email": "tg@example.com"},
        headers=my_headers(client, "tg@example.com"),
    )
    assert link_resp.status_code == 200, link_resp.text
    link = link_resp.json()
    assert link["code"] and len(link["code"]) >= 8
    assert link["bot_configured"] is False
    assert "TELEGRAM_BOT_TOKEN" in link["instructions"]

    # Неверный код не привязывает чат, но бот отвечает в чат
    bad = client.post(
        "/api/telegram/webhook",
        json={"message": {"chat": {"id": 555}, "text": "/start WRONGCODE"}},
    )
    assert bad.status_code == 200 and bad.json()["linked"] is False

    # /start <code> привязывает chat_id и присылает существующий билет с QR
    ok = client.post(
        "/api/telegram/webhook",
        json={"message": {"chat": {"id": 555}, "text": f"/start {link['code']}"}},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["linked"] is True and ok.json()["tickets"] == 1

    from sqlalchemy import select

    from app.models import TelegramLink, TelegramMessage

    db = current_db()
    row = db.scalar(select(TelegramLink).where(TelegramLink.email == "tg@example.com"))
    assert row is not None and row.chat_id == 555 and row.link_code is None
    msgs = list(db.scalars(select(TelegramMessage).where(TelegramMessage.chat_id == 555)).all())
    ticket_msgs = [m for m in msgs if m.kind == "ticket_linked"]
    assert len(ticket_msgs) == 1
    assert code in ticket_msgs[0].text and event["title"] in ticket_msgs[0].text
    db.close()

    # Новая покупка этим email на другое событие → уведомление с билетом уходит автоматически
    other_event = next(e for e in client.get("/api/events").json() if e["id"] != event["id"])
    second = buy(client, other_event, "tg@example.com", other_event["ticket_types"][0]["id"])
    assert second.status_code == 201, second.text
    db = current_db()
    auto = list(
        db.scalars(
            select(TelegramMessage).where(TelegramMessage.chat_id == 555, TelegramMessage.kind == "ticket")
        ).all()
    )
    assert len(auto) == 1 and second.json()["code"] in auto[0].text
    db.close()

    # /tickets повторно присылает все активные билеты, /help показывает команды
    resend = client.post(
        "/api/telegram/webhook", json={"message": {"chat": {"id": 555}, "text": "/tickets"}}
    )
    assert resend.status_code == 200 and resend.json()["tickets"] == 2
    help_resp = client.post(
        "/api/telegram/webhook", json={"message": {"chat": {"id": 555}, "text": "/help"}}
    )
    assert help_resp.status_code == 200
    db = current_db()
    help_msgs = list(
        db.scalars(
            select(TelegramMessage).where(
                TelegramMessage.chat_id == 555, TelegramMessage.kind == "info"
            )
        ).all()
    )
    assert any("/tickets" in m.text for m in help_msgs)
    db.close()

    # Секрет webhook проверяется, если задан
    settings.telegram_webhook_secret = "s3cret"
    try:
        assert client.post("/api/telegram/webhook", json={}).status_code == 403
        allowed = client.post(
            "/api/telegram/webhook",
            json={"message": {"chat": {"id": 777}, "text": "hello"}},
            headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"},
        )
        assert allowed.status_code == 200
    finally:
        settings.telegram_webhook_secret = ""


# ---------- Напоминание за 24 часа ----------


def test_reminder_24h_sent_once(client: TestClient):
    owner = login(client)
    soon = datetime.now(timezone.utc) + timedelta(hours=10)
    created = client.post(
        "/api/admin/events",
        json={"title": "SOON EVENT", "date": soon.isoformat(), "price": 0, "capacity": 10},
        headers=owner,
    )
    assert created.status_code == 201, created.text
    event = created.json()
    bought = buy(client, event, "remind@example.com")
    assert bought.status_code == 201, bought.text
    code = bought.json()["code"]

    # Привязываем Telegram: при линковке билет уже отправляется, напоминания ещё нет
    link = client.post(
        "/api/telegram/link-code",
        json={"email": "remind@example.com"},
        headers=my_headers(client, "remind@example.com"),
    ).json()
    assert client.post(
        "/api/telegram/webhook",
        json={"message": {"chat": {"id": 999}, "text": f"/start {link['code']}"}},
    ).json()["linked"] is True

    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app.models import TelegramMessage, Ticket
    from app.telegram import send_due_reminders

    db = current_db()
    engine = db.get_bind()
    db.close()
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    assert send_due_reminders(factory) == 1
    assert send_due_reminders(factory) == 0  # один раз на билет

    db = current_db()
    reminders = list(
        db.scalars(
            select(TelegramMessage).where(TelegramMessage.chat_id == 999, TelegramMessage.kind == "reminder")
        ).all()
    )
    assert len(reminders) == 1
    assert code in reminders[0].text and "SOON EVENT" in reminders[0].text
    assert reminders[0].sent is True  # без токена бота сообщение считается записанным в outbox
    ticket_row = db.scalar(select(Ticket).where(Ticket.code == code))
    assert ticket_row.reminder_sent_at is not None
    db.close()

    # Событие далеко за пределами 24 часов — напоминание не создаётся
    far = datetime.now(timezone.utc) + timedelta(days=5)
    far_event = client.post(
        "/api/admin/events", json={"title": "FAR EVENT", "date": far.isoformat(), "price": 0}, headers=owner
    ).json()
    buy(client, far_event, "remind@example.com")
    assert send_due_reminders(factory) == 0


# ---------- Telegram long-polling (getUpdates) с реальным токеном ----------


def test_telegram_polling_processes_updates(client: TestClient, monkeypatch):
    from sqlalchemy import select
    from sqlalchemy.orm import sessionmaker

    from app import telegram as telegram_module
    from app.models import TelegramLink, TelegramMessage

    event = first_event(client)
    bought = buy(client, event, "poll@example.com", event["ticket_types"][0]["id"])
    assert bought.status_code == 201, bought.text
    ticket_code = bought.json()["code"]
    link = client.post(
        "/api/telegram/link-code",
        json={"email": "poll@example.com"},
        headers=my_headers(client, "poll@example.com"),
    ).json()

    calls: list[tuple[str, dict, bool]] = []

    def fake_call_api_result(method, payload, files=None, timeout=10):
        calls.append((method, payload, bool(files)))
        if method == "getUpdates":
            if payload.get("offset", 0) > 100:
                return True, [], None
            return (
                True,
                [
                    {
                        "update_id": 100,
                        "message": {"chat": {"id": 4242}, "text": f"/start {link['code']}"},
                    }
                ],
                None,
            )
        if method in ("sendMessage", "sendPhoto"):
            return True, {"message_id": 1}, None
        return False, None, "unexpected method"

    monkeypatch.setattr(settings, "telegram_bot_token", "test-token")
    monkeypatch.setattr(telegram_module, "_call_api_result", fake_call_api_result)

    db = current_db()
    engine = db.get_bind()
    db.close()
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    handled, offset = telegram_module.poll_updates_once(None, timeout=0, session_factory=factory)
    assert handled == 1 and offset == 101

    methods = [method for method, _payload, _has_files in calls]
    assert methods[0] == "getUpdates"
    assert "sendMessage" in methods  # подтверждение привязки
    assert "sendPhoto" in methods  # билет с QR-фото
    assert any(has_files for method, _payload, has_files in calls if method == "sendPhoto")

    # Повторный опрос с новым offset без новых update'ов ничего не делает
    assert telegram_module.poll_updates_once(offset, timeout=0, session_factory=factory) == (0, 101)

    db = current_db()
    row = db.scalar(select(TelegramLink).where(TelegramLink.email == "poll@example.com"))
    assert row is not None and row.chat_id == 4242 and row.link_code is None
    msgs = list(db.scalars(select(TelegramMessage).where(TelegramMessage.chat_id == 4242)).all())
    assert all(m.sent is True for m in msgs)
    ticket_msgs = [m for m in msgs if m.kind == "ticket_linked"]
    assert len(ticket_msgs) == 1 and ticket_code in ticket_msgs[0].text
    db.close()
