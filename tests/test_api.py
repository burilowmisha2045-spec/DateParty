from __future__ import annotations

import io

from fastapi.testclient import TestClient


def auth_headers(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/auth/login", json={"email": "admin@dateparty.local", "password": "admin123"}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def ticket_json(event: dict, email: str, participants: list[str] | None = None, **extra) -> dict:
    """Тело покупки билета: для событий с типами билетов выбираем первый доступный тип."""
    body = {"event_id": event["id"], "email": email, "participants": participants or [], **extra}
    types = event.get("ticket_types") or []
    if types:
        body.setdefault("ticket_type_id", types[0]["id"])
    return body


def test_health(client: TestClient):
    assert client.get("/health").json() == {"status": "ok"}


def test_public_endpoints(client: TestClient):
    events = client.get("/api/events").json()
    assert len(events) == 3
    assert events[0]["title"] == "DATE PARTY"
    assert events[0]["place"] == "ВАГОНКА"
    assert events[0]["published"] is True

    event = client.get(f"/api/events/{events[0]['id']}").json()
    assert event["title"] == events[0]["title"]
    assert client.get("/api/events/00000000-0000-0000-0000-000000000000").status_code == 404

    recaps = client.get("/api/recaps").json()
    assert len(recaps) == 3
    assert all(r["image"].startswith("https://images.unsplash.com") for r in recaps)

    assert len(client.get("/api/partners").json()) == 3
    assert len(client.get("/api/contacts").json()) == 3
    settings = client.get("/api/settings").json()
    assert settings["bg"] == "#080808"


def test_ticket_creation(client: TestClient):
    event = client.get("/api/events").json()[0]
    response = client.post(
        "/api/tickets",
        json=ticket_json(event, "guest@example.com", ["  Anna ", "", "Bob"]),
    )
    assert response.status_code == 201, response.text
    ticket = response.json()
    assert ticket["participants"] == ["Anna", "Bob"]
    assert len(ticket["code"]) == 10
    # QR payload is a signed token: uuid.hmac. UUID is a DB identifier, HMAC key is not in DB.
    from app.ticket_tokens import verify_ticket_qr

    assert "." in ticket["qr_payload"]
    assert verify_ticket_qr(ticket["qr_payload"]) == ticket["qr_payload"].split(".", 1)[0]
    assert ticket["qr_data_url"].startswith("data:image/png;base64,")

    bad = client.post("/api/tickets", json={"event_id": event["id"], "email": "not-an-email"})
    assert bad.status_code == 422


def test_admin_requires_auth(client: TestClient):
    assert client.get("/api/admin/events").status_code == 401
    assert client.post("/api/auth/login", json={"email": "admin@dateparty.local", "password": "wrong"}).status_code == 401


def test_admin_event_crud(client: TestClient):
    headers = auth_headers(client)
    events = client.get("/api/admin/events", headers=headers).json()
    assert len(events) == 3

    created = client.post(
        "/api/admin/events",
        json={"title": "NEW PARTY", "date_label": "01 JAN 2027", "accent": "#ff0000"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    assert created.json()["accent"] == "#ff0000"

    updated = client.put(
        f"/api/admin/events/{event_id}", json={"title": "EDITED PARTY", "published": False}, headers=headers
    )
    assert updated.status_code == 200
    assert updated.json()["title"] == "EDITED PARTY"
    assert updated.json()["published"] is False
    assert len(client.get("/api/events").json()) == 3  # draft is hidden (3 seeded events remain)

    assert client.delete(f"/api/admin/events/{event_id}", headers=headers).status_code == 204
    assert client.get(f"/api/admin/events/{event_id}", headers=headers).status_code == 404


def test_admin_settings_and_contacts(client: TestClient):
    headers = auth_headers(client)
    updated = client.put("/api/admin/settings", json={"bg": "#ffffff", "text": "#000000"}, headers=headers)
    assert updated.status_code == 200
    assert client.get("/api/settings").json()["bg"] == "#ffffff"

    contacts = client.get("/api/contacts").json()
    payload = {"contacts": [{"type": "Email", "value": "new@example.com", "url": "mailto:new@example.com"}]}
    response = client.put("/api/admin/contacts", json=payload, headers=headers)
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert contacts[0]["type"] == "Instagram"  # old data untouched in this test snapshot


def test_admin_media_upload(client: TestClient):
    headers = auth_headers(client)
    event_id = client.get("/api/admin/events", headers=headers).json()[0]["id"]
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\xf0"
        b"\x1f\x00\x05\x05\x02\x00\xb5\xb5\x1c\xbf\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    response = client.post(
        "/api/admin/media",
        headers=headers,
        data={"event_id": event_id, "kind": "photo", "caption": "test"},
        files={"file": ("test.png", io.BytesIO(png), "image/png")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["url"].startswith("/uploads/")
    assert response.json()["caption"] == "test"

    bad = client.post(
        "/api/admin/media",
        headers=headers,
        data={"event_id": event_id},
        files={"file": ("virus.exe", io.BytesIO(b"x"), "application/octet-stream")},
    )
    assert bad.status_code == 400


def test_recap_crud(client: TestClient):
    headers = auth_headers(client)
    created = client.post(
        "/api/admin/recaps",
        json={"title": "NEW RECAP", "date": "DEC 2026", "image": "https://example.com/a.jpg"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    recap_id = created.json()["id"]
    assert any(r["id"] == recap_id for r in client.get("/api/recaps").json())

    updated = client.put(
        f"/api/admin/recaps/{recap_id}",
        json={"title": "EDITED RECAP", "date": "DEC 2026", "image": "https://example.com/b.jpg"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["image"] == "https://example.com/b.jpg"

    assert client.delete(f"/api/admin/recaps/{recap_id}", headers=headers).status_code == 204


def test_ticket_verify_and_check_in(client: TestClient):
    event = client.get("/api/events").json()[0]
    created = client.post(
        "/api/tickets",
        json=ticket_json(event, "guest@example.com", ["Anna", "Bob"]),
    )
    assert created.status_code == 201, created.text
    ticket = created.json()
    assert ticket["status"] == "issued"
    assert ticket["checked_in_at"] is None

    # публичный verify по короткому коду больше не работает (код есть в дампе БД)
    assert client.get(f"/api/tickets/verify?code={ticket['code']}").json()["found"] is False

    # сырой UUID из БД без HMAC-подписи тоже не принимается
    raw_uuid = ticket["qr_payload"].split(".", 1)[0]
    assert client.get(f"/api/tickets/verify?code={raw_uuid}").json()["found"] is False

    # verify по подписанному QR-токену
    by_uuid = client.get(f"/api/tickets/verify?code={ticket['qr_payload']}").json()
    assert by_uuid["found"] is True
    assert by_uuid["status"] == "issued"
    assert by_uuid["event_title"] == event["title"]
    assert by_uuid["participants"] == ["Anna", "Bob"]
    assert by_uuid["code"] == ticket["code"]

    # неизвестный код
    assert client.get("/api/tickets/verify?code=UNKNOWN123").json()["found"] is False

    # сотрудник может найти билет по короткому коду через админский verify
    headers = auth_headers(client)
    staff_verify = client.get(f"/api/admin/tickets/verify?code={ticket['code']}", headers=headers).json()
    assert staff_verify["found"] is True and staff_verify["code"] == ticket["code"]
    assert client.get(f"/api/admin/tickets/verify?code={ticket['code']}").status_code == 401

    # check-in требует авторизации
    assert client.post(f"/api/admin/tickets/{ticket['code']}/check-in").status_code == 401

    ok = client.post(f"/api/admin/tickets/{ticket['code']}/check-in", headers=headers)
    assert ok.status_code == 200, ok.text
    assert ok.json()["status"] == "checked_in"
    assert ok.json()["checked_in_at"] is not None

    # антидубль: повторный вход -> 409
    again = client.post(f"/api/admin/tickets/{ticket['code']}/check-in", headers=headers)
    assert again.status_code == 409

    # verify теперь показывает checked_in
    verify2 = client.get(f"/api/tickets/verify?code={ticket['qr_payload']}").json()
    assert verify2["status"] == "checked_in"
    assert verify2["checked_in_at"] is not None

    # отменённый билет нельзя пропустить; восстановление работает
    other = client.post(
        "/api/tickets",
        json=ticket_json(event, "guest2@example.com", ["Max"]),
    ).json()
    assert client.post(f"/api/admin/tickets/{other['code']}/cancel", headers=headers).status_code == 200
    assert client.post(f"/api/admin/tickets/{other['code']}/check-in", headers=headers).status_code == 409
    assert client.post(f"/api/admin/tickets/{other['code']}/reinstate", headers=headers).json()["status"] == "issued"

    # список билетов в админке + фильтры
    tickets = client.get("/api/admin/tickets", headers=headers).json()
    assert len(tickets) == 2
    assert all("event_title" in t for t in tickets)
    by_status = client.get("/api/admin/tickets?status=checked_in", headers=headers).json()
    assert len(by_status) == 1
    by_q = client.get("/api/admin/tickets?q=guest2", headers=headers).json()
    assert len(by_q) == 1


def test_qr_file_is_one_time(client: TestClient):
    """QR сохраняется в папку после покупки и удаляется после входа — 1 QR = 1 вход."""
    from app import qr_store

    event = client.get("/api/events").json()[0]
    headers = auth_headers(client)

    created = client.post(
        "/api/tickets",
        json=ticket_json(event, "qr@example.com", ["Anna"]),
    )
    assert created.status_code == 201, created.text
    ticket = created.json()
    path = qr_store.qr_path(ticket["code"])
    assert path is not None and path.is_file()
    assert path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    # пока билет не использован — файл на месте
    assert client.get(f"/api/tickets/verify?code={ticket['qr_payload']}").json()["status"] == "issued"
    assert path.is_file()

    # первый вход: успех, файл QR удалён из папки
    ok = client.post(f"/api/admin/tickets/{ticket['code']}/check-in", headers=headers)
    assert ok.status_code == 200, ok.text
    assert not path.exists()

    # повторный скан того же QR: 409, файл не возвращается
    again = client.post(f"/api/admin/tickets/{ticket['code']}/check-in", headers=headers)
    assert again.status_code == 409
    assert not path.exists()

    # отмена удаляет QR из папки, восстановление возвращает его
    second = client.post(
        "/api/tickets",
        json=ticket_json(event, "qr2@example.com", ["Bob"]),
    ).json()
    second_path = qr_store.qr_path(second["code"])
    assert second_path is not None and second_path.is_file()
    assert client.post(f"/api/admin/tickets/{second['code']}/cancel", headers=headers).status_code == 200
    assert not second_path.exists()
    assert client.post(f"/api/admin/tickets/{second['code']}/reinstate", headers=headers).status_code == 200
    assert second_path.is_file()

    # удаление события убирает QR его билетов
    assert client.delete(f"/api/admin/events/{event['id']}", headers=headers).status_code == 204
    assert not second_path.exists()

    # недопустимые имена кодов не дают выйти за пределы папки
    assert qr_store.qr_path("../secret") is None


def test_qr_concurrent_check_in_only_one_wins(tmp_path):
    """Два одновременных check-in одного билета: ровно один 200, второй 409 (отдельные соединения к БД)."""
    from concurrent.futures import ThreadPoolExecutor

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app import qr_store
    from app.db import Base, get_db
    from app.main import app
    from app.seed import seed_defaults

    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'race.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    RaceSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    seed_defaults(RaceSession)

    def override_get_db():
        with RaceSession() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as race_client:
            event = race_client.get("/api/events").json()[0]
            ticket = race_client.post(
                "/api/tickets",
                json=ticket_json(event, "race@example.com", ["Anna"]),
            ).json()
            headers = auth_headers(race_client)

            def attempt(_):
                return race_client.post(
                    f"/api/admin/tickets/{ticket['code']}/check-in", headers=headers
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                codes = sorted(pool.map(attempt, range(2)))
            assert codes == [200, 409]

            path = qr_store.qr_path(ticket["code"])
            assert path is not None and not path.exists()
            check = race_client.get(f"/api/tickets/verify?code={ticket['qr_payload']}").json()
            assert check["status"] == "checked_in"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
