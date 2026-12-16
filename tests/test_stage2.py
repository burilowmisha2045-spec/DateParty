"""Тесты Этапа 2: идемпотентность, дедуп email+event, rate limit, роли, дашборд+CSV, Alembic."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.config import settings
from app.rate_limit import ticket_limiter


def login(client: TestClient, email: str = "admin@dateparty.local", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def first_event(client: TestClient) -> dict:
    return client.get("/api/events").json()[0]


def ticket_body(event: dict, email: str, participants: list[str] | None = None, **extra) -> dict:
    """Тело покупки: для событий с типами билетов подставляем первый доступный тип."""
    body = {"event_id": event["id"], "email": email, "participants": participants or [], **extra}
    types = event.get("ticket_types") or []
    if types:
        body.setdefault("ticket_type_id", types[0]["id"])
    return body


# ---------- Идемпотентность и дедуп ----------


def test_idempotency_key_returns_same_ticket(client: TestClient):
    event = first_event(client)
    body = ticket_body(event, "idem@example.com", ["Anna"])

    first = client.post("/api/tickets", json=body, headers={"Idempotency-Key": "buy-001"})
    assert first.status_code == 201, first.text
    ticket = first.json()
    assert "idempotent-replayed" not in {k.lower() for k in first.headers}

    again = client.post("/api/tickets", json=body, headers={"Idempotency-Key": "buy-001"})
    assert again.status_code == 200, again.text
    assert again.json()["code"] == ticket["code"]
    assert again.json()["id"] == ticket["id"]
    assert again.headers.get("Idempotent-Replayed") == "true"

    # Тот же ключ с другим телом запроса — конфликт
    other = client.post(
        "/api/tickets",
        json={**body, "participants": ["Bob"]},
        headers={"Idempotency-Key": "buy-001"},
    )
    assert other.status_code == 409

    # В БД ровно один билет
    tickets = client.get("/api/admin/tickets?q=idem@example.com", headers=login(client)).json()
    assert len(tickets) == 1

    # Слишком длинный ключ — 400
    too_long = client.post("/api/tickets", json={**body, "email": "long@example.com"}, headers={"Idempotency-Key": "x" * 200})
    assert too_long.status_code == 400


def test_duplicate_email_event_does_not_leak_existing_ticket(client: TestClient):
    event = first_event(client)
    headers = login(client)

    first = client.post(
        "/api/tickets",
        json=ticket_body(event, "Dup@Example.com", ["Anna"]),
    )
    assert first.status_code == 201, first.text
    ticket = first.json()
    assert ticket["email"] == "dup@example.com"  # email нормализован

    # Повторный запрос с тем же email и другим Idempotency-Key не должен отдавать чужой QR.
    second = client.post(
        "/api/tickets",
        json=ticket_body(event, "  DUP@example.com ", ["Anna", "Bob"]),
        headers={"Idempotency-Key": "another-key"},
    )
    assert second.status_code == 409, second.text
    assert ticket["code"] not in second.text

    found = client.get("/api/admin/tickets?q=dup@example.com", headers=headers).json()
    assert len(found) == 1

    # После отмены публичный повтор тоже не восстанавливает и не отдаёт билет.
    assert client.post(f"/api/admin/tickets/{ticket['code']}/cancel", headers=headers).status_code == 200
    third = client.post(
        "/api/tickets",
        json=ticket_body(event, "dup@example.com", ["Anna"]),
    )
    assert third.status_code == 409, third.text
    assert ticket["code"] not in third.text
    assert len(client.get("/api/admin/tickets?q=dup@example.com", headers=headers).json()) == 1


def test_concurrent_purchase_respects_capacity(client: TestClient, monkeypatch):
    """Две одновременные покупки на capacity=1 не должны продать два билета."""
    monkeypatch.setattr(settings, "rate_limit_tickets_max", 0)
    headers = login(client)
    created = client.post(
        "/api/admin/events",
        json={"title": "RACE CAPACITY", "price": 0, "capacity": 1},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    event = created.json()
    bodies = [
        {"event_id": event["id"], "email": "race-a@example.com", "participants": []},
        {"event_id": event["id"], "email": "race-b@example.com", "participants": []},
    ]

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda body: client.post("/api/tickets", json=body), bodies))

    assert sorted(r.status_code for r in responses) == [201, 409]
    assert client.get(f"/api/events/{event['id']}").json()["sold"] == 1


# ---------- Rate limit ----------


def test_rate_limit_on_ticket_creation(client: TestClient, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_tickets_max", 2)
    monkeypatch.setattr(settings, "rate_limit_tickets_window_seconds", 60)
    ticket_limiter.reset()
    event = first_event(client)

    for i in range(2):
        ok = client.post(
            "/api/tickets",
            json=ticket_body(event, f"rl{i}@example.com", ["A"]),
        )
        assert ok.status_code == 201, ok.text

    blocked = client.post(
        "/api/tickets",
        json=ticket_body(event, "rl-blocked@example.com", ["A"]),
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "Слишком много запросов" in blocked.json()["detail"]
    # Билет для заблокированного запроса не создан
    headers = login(client)
    assert client.get("/api/admin/tickets?q=rl-blocked@example.com", headers=headers).json() == []


# ---------- Роли owner / manager ----------


def test_manager_can_manage_events_tickets_media_but_not_settings_or_admins(client: TestClient):
    manager = login(client, "manager@dateparty.local", "manager123")
    owner = login(client)

    # manager: события, билеты, медиа, дашборд — можно
    events = client.get("/api/admin/events", headers=manager)
    assert events.status_code == 200
    created = client.post(
        "/api/admin/events", json={"title": "MANAGER EVENT", "price": 300}, headers=manager
    )
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    assert client.get(f"/api/admin/events/{event_id}", headers=manager).status_code == 200
    assert client.get("/api/admin/tickets", headers=manager).status_code == 200
    assert client.get("/api/admin/dashboard", headers=manager).status_code == 200
    assert client.get("/api/admin/dashboard/export.csv", headers=manager).status_code == 200
    media = client.post(
        "/api/admin/media/url",
        json={"event_id": event_id, "kind": "photo", "url": "https://example.com/a.jpg"},
        headers=manager,
    )
    assert media.status_code == 201, media.text

    # manager: настройки, партнёры, контакты, админы — 403
    assert client.get("/api/admin/settings", headers=manager).status_code == 403
    assert client.put("/api/admin/settings", json={"bg": "#111111"}, headers=manager).status_code == 403
    assert client.post("/api/admin/partners", json={"name": "X"}, headers=manager).status_code == 403
    assert client.post(
        "/api/admin/contacts", json={"type": "Email", "value": "x@example.com"}, headers=manager
    ).status_code == 403
    assert client.get("/api/admin/admins", headers=manager).status_code == 403
    assert client.post(
        "/api/admin/admins", json={"email": "new@example.com", "password": "secret1", "role": "manager"}, headers=manager
    ).status_code == 403

    # owner: всё то же + настройки и админы
    assert client.get("/api/admin/settings", headers=owner).status_code == 200
    assert client.get("/api/admin/admins", headers=owner).status_code == 200


def test_owner_manages_admins(client: TestClient):
    owner = login(client)
    managers = client.get("/api/admin/admins", headers=owner).json()
    assert any(a["role"] == "manager" and a["email"] == "manager@dateparty.local" for a in managers)
    owner_row = next(a for a in managers if a["role"] == "owner")

    # создание нового менеджера
    created = client.post(
        "/api/admin/admins",
        json={"email": "New.Manager@Example.com", "password": "secret1", "role": "manager"},
        headers=owner,
    )
    assert created.status_code == 201, created.text
    new_id = created.json()["id"]
    assert created.json()["email"] == "new.manager@example.com"
    assert created.json()["role"] == "manager"
    new_manager = login(client, "new.manager@example.com", "secret1")
    assert client.get("/api/admin/events", headers=new_manager).status_code == 200
    assert client.get("/api/admin/settings", headers=new_manager).status_code == 403

    # дубль email
    dup = client.post(
        "/api/admin/admins",
        json={"email": "new.manager@example.com", "password": "secret1", "role": "manager"},
        headers=owner,
    )
    assert dup.status_code == 409

    # смена роли и пароля
    updated = client.put(
        f"/api/admin/admins/{new_id}", json={"role": "owner", "password": "secret2"}, headers=owner
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["role"] == "owner"
    promoted = login(client, "new.manager@example.com", "secret2")
    assert client.get("/api/admin/settings", headers=promoted).status_code == 200

    # отключение → вход запрещён
    assert client.put(f"/api/admin/admins/{new_id}", json={"is_active": False}, headers=owner).status_code == 200
    assert client.post(
        "/api/auth/login", json={"email": "new.manager@example.com", "password": "secret2"}
    ).status_code == 401

    # нельзя разжаловать/удалить самого себя
    assert client.put(f"/api/admin/admins/{owner_row['id']}", json={"role": "manager"}, headers=owner).status_code == 400
    assert client.delete(f"/api/admin/admins/{owner_row['id']}", headers=owner).status_code == 400

    # удаление
    assert client.delete(f"/api/admin/admins/{new_id}", headers=owner).status_code == 204
    assert all(a["id"] != new_id for a in client.get("/api/admin/admins", headers=owner).json())


# ---------- Дашборд, гости, CSV ----------


def test_dashboard_revenue_conversion_guests_and_csv(client: TestClient):
    owner = login(client)
    created = client.post(
        "/api/admin/events", json={"title": "DASH EVENT", "date_label": "01 FEB 2027", "price": 500}, headers=owner
    )
    assert created.status_code == 201, created.text
    event = created.json()
    assert event["price"] == 500
    event_id = event["id"]

    # гости: 2 билета, 3 участника, цена зафиксирована из события
    t1 = client.post(
        "/api/tickets", json={"event_id": event_id, "email": "dash1@example.com", "participants": ["Anna", "Bob"]}
    )
    assert t1.status_code == 201, t1.text
    assert t1.json()["price"] == 500
    t2 = client.post(
        "/api/tickets", json={"event_id": event_id, "email": "dash2@example.com", "participants": ["Cara"]}
    )
    assert t2.status_code == 201, t2.text

    # цену события меняем после покупки — в билетах остаётся старая цена
    assert client.put(f"/api/admin/events/{event_id}", json={"price": 700}, headers=owner).status_code == 200
    t3 = client.post(
        "/api/tickets", json={"event_id": event_id, "email": "dash3@example.com", "participants": ["Dan"]}
    )
    assert t3.status_code == 201
    assert t3.json()["price"] == 700

    # 4 просмотра события → продано 3 билета, выручка 500+500+700=1700, гости 4
    for _ in range(4):
        assert client.post(f"/api/events/{event_id}/view").status_code == 200

    dash = client.get("/api/admin/dashboard", headers=owner)
    assert dash.status_code == 200, dash.text
    stats = next(e for e in dash.json()["events"] if e["event_id"] == event_id)
    assert stats["views"] == 4
    assert stats["sold"] == 3
    assert stats["guests"] == 4
    assert stats["revenue"] == 1700
    assert stats["conversion"] == 75.0  # 3 / 4 * 100
    assert stats["checked_in"] == 0
    assert stats["attendance"] == 0.0
    assert dash.json()["totals"]["revenue"] >= 1700

    # один вход и одна отмена
    assert client.post(f"/api/admin/tickets/{t1.json()['code']}/check-in", headers=owner).status_code == 200
    assert client.post(f"/api/admin/tickets/{t3.json()['code']}/cancel", headers=owner).status_code == 200

    stats = next(
        e for e in client.get("/api/admin/dashboard", headers=owner).json()["events"] if e["event_id"] == event_id
    )
    assert stats["sold"] == 2
    assert stats["checked_in"] == 1
    assert stats["cancelled"] == 1
    assert stats["revenue"] == 1000
    assert stats["guests"] == 3
    assert stats["conversion"] == 50.0  # 2 / 4 * 100
    assert stats["attendance"] == 50.0  # 1 / 2 * 100

    # список гостей с фильтрами
    guests = client.get(f"/api/admin/dashboard/guests?event_id={event_id}", headers=owner).json()
    assert len(guests) == 3
    assert {g["email"] for g in guests} == {"dash1@example.com", "dash2@example.com", "dash3@example.com"}
    checked = client.get(
        f"/api/admin/dashboard/guests?event_id={event_id}&status=checked_in", headers=owner
    ).json()
    assert [g["email"] for g in checked] == ["dash1@example.com"]
    assert checked[0]["checked_in_at"] is not None
    by_q = client.get(f"/api/admin/dashboard/guests?event_id={event_id}&q=dash2", headers=owner).json()
    assert len(by_q) == 1
    assert client.get(
        f"/api/admin/dashboard/guests?event_id={event_id}&status=bogus", headers=owner
    ).status_code == 400

    # CSV
    csv_resp = client.get(f"/api/admin/dashboard/export.csv?event_id={event_id}", headers=owner)
    assert csv_resp.status_code == 200, csv_resp.text
    assert csv_resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv_resp.headers["content-disposition"]
    text = csv_resp.content.decode("utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines[0].startswith("Код билета;Мероприятие;Email;Участники;Статус;Цена")
    assert len(lines) == 4  # заголовок + 3 гостя
    assert any("dash1@example.com" in line and "Вошёл" in line and ";500;" in line for line in lines)
    assert any("dash3@example.com" in line and "Отменён" in line and ";700;" in line for line in lines)

    # CSV требует авторизации
    assert client.get(f"/api/admin/dashboard/export.csv?event_id={event_id}").status_code == 401


# ---------- Alembic ----------


def test_alembic_migrations_create_fresh_schema(tmp_path, monkeypatch):
    """run_migrations() (вызывается в init_db при старте) поднимает схему с нуля до head."""
    from sqlalchemy import create_engine, inspect, text

    import app.db as db_module

    engine = create_engine(f"sqlite+pysqlite:///{tmp_path / 'mig.db'}")
    monkeypatch.setattr(db_module, "engine", engine)
    try:
        db_module.run_migrations()
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "0003_stage3"
        tables = set(inspect(engine).get_table_names())
        assert {
            "admins", "events", "event_media", "tickets", "partners", "contacts",
            "site_settings", "idempotency_keys", "alembic_version",
            "ticket_types", "promo_codes", "magic_login_codes", "telegram_links", "telegram_messages",
        } <= tables
        columns = {c["name"] for c in inspect(engine).get_columns("tickets")}
        assert {
            "price", "checked_in_at", "ticket_type_id", "ticket_type_name",
            "promo_code", "discount", "reminder_sent_at",
        } <= columns
        event_columns = {c["name"] for c in inspect(engine).get_columns("events")}
        assert "capacity" in event_columns
        # повторный запуск идемпотентен
        db_module.run_migrations()
    finally:
        engine.dispose()
