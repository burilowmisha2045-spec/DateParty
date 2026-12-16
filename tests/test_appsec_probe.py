"""Динамические security-пробы по OWASP-категориям: инъекции, XSS/CSRF/SSRF/BOLA,
обход бизнес-логики. Все данные создаются в изолированной in-memory БД фикстуры client.
"""
from __future__ import annotations

import urllib.request
from datetime import datetime, timedelta, timezone

import jwt
from fastapi.testclient import TestClient

from app.config import settings
from app.security import create_tickets_token


def login(client: TestClient, email: str = "admin@dateparty.local", password: str = "admin123") -> dict[str, str]:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def create_event(client: TestClient, headers: dict[str, str], **extra) -> dict:
    body = {"title": "SECURITY PROBE EVENT", "price": 0, **extra}
    response = client.post("/api/admin/events", json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def buy(client: TestClient, event_id: str, email: str, **extra) -> dict:
    response = client.post(
        "/api/tickets",
        json={"event_id": event_id, "email": email, "participants": ["Probe User"], **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_sqli_payloads_are_parameterized(client: TestClient):
    owner = login(client)

    # Обход входа через SQL-инъекцию.
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "admin@dateparty.local' OR '1'='1", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Спецсимволы в данных сохраняются буквально и не ломают выборки.
    title = "SQLI ' OR '1'='1 --"
    event = create_event(client, owner, title=title)
    assert event["title"] == title
    assert client.get(f"/api/events/{event['id']}").json()["title"] == title

    # Поиск по билетам не возвращает все записи по булевой инъекции.
    search = client.get("/api/admin/tickets", params={"q": "' OR 1=1 --"}, headers=owner)
    assert search.status_code == 200 and search.json() == []

    # Публичная проверка билета и промокод не интерпретируют SQL-строку.
    verify = client.get("/api/tickets/verify", params={"code": "' OR 1=1 --"})
    assert verify.status_code == 200 and verify.json()["found"] is False

    promo = client.post(
        "/api/promo-codes/validate",
        json={"event_id": event["id"], "code": "X' OR '1'='1"},
    )
    assert promo.status_code == 200 and promo.json()["valid"] is False

    # Некорректный UUID в пути отклоняется валидатором, а не уходит в SQL.
    assert client.get("/api/events/1' OR '1'='1").status_code == 422


def test_ssti_command_injection_and_stored_xss_escaping(client: TestClient):
    owner = login(client)
    payload = "SSTI{{7*7}} CMD$(id) <script>alert(1)</script>"
    event = create_event(client, owner, title=payload, date_label="DEC 2026")
    assert event["title"] == payload  # шаблоны/команды не исполняются на сервере

    public = client.get("/api/events").json()
    stored = next(e for e in public if e["id"] == event["id"])
    assert stored["title"] == payload

    og_html = client.get(f"/og/event/{event['id']}")
    assert og_html.status_code == 200
    html = og_html.text
    assert "SSTI49" not in html  # {{7*7}} не вычислен шаблонизатором
    assert "uid=" not in html  # $(id) не выполнен
    assert "<script>alert(1)</script>" not in html  # HTML-инъекция экранирована
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "{{7*7}}" in html

    svg = client.get(f"/og/event/{event['id']}/card.svg")
    assert svg.status_code == 200
    assert "<script>alert(1)</script>" not in svg.text
    assert "uid=" not in svg.text
    assert "SSTI49" not in svg.text


def test_cors_csrf_protection(client: TestClient):
    evil_origin = "https://evil.example"
    simple = client.get("/api/events", headers={"Origin": evil_origin})
    assert simple.status_code == 200
    assert evil_origin not in simple.headers.get("access-control-allow-origin", "")

    preflight = client.options(
        "/api/admin/settings",
        headers={
            "Origin": evil_origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert evil_origin not in preflight.headers.get("access-control-allow-origin", "")

    # Сессия админа — Bearer-токен, а не cookie: браузер не приложит её автоматически.
    login_response = client.post(
        "/api/auth/login",
        json={"email": "admin@dateparty.local", "password": "admin123"},
    )
    assert login_response.status_code == 200
    assert "set-cookie" not in login_response.headers

    csrf_attempt = client.put(
        "/api/admin/settings",
        json={"bg": "#000000"},
        headers={"Origin": evil_origin, "Content-Type": "application/json"},
    )
    assert csrf_attempt.status_code == 401


def test_broken_access_control_and_idor(client: TestClient):
    owner = login(client)
    manager = login(client, "manager@dateparty.local", "manager123")
    manager_me = client.get("/api/auth/me", headers=manager).json()

    # Manager не допускается к owner-функциям.
    assert client.get("/api/admin/settings", headers=manager).status_code == 403
    assert client.put("/api/admin/settings", json={"bg": "#111111"}, headers=manager).status_code == 403
    assert client.post("/api/admin/partners", json={"name": "X"}, headers=manager).status_code == 403
    assert client.post(
        "/api/admin/contacts", json={"type": "Email", "value": "x@example.com"}, headers=manager
    ).status_code == 403
    assert client.get("/api/admin/admins", headers=manager).status_code == 403
    assert client.post(
        "/api/admin/admins",
        json={"email": "new-owner@example.com", "password": "password123", "role": "owner"},
        headers=manager,
    ).status_code == 403

    # Разрешённые staff-функции остаются доступны manager.
    assert client.get("/api/admin/dashboard", headers=manager).status_code == 200
    assert client.get("/api/admin/events", headers=manager).status_code == 200
    assert client.get("/api/admin/tickets", headers=manager).status_code == 200

    # Подмена claim role в валидно подписанном токене не повышает права: роль берётся из БД.
    now = datetime.now(timezone.utc)
    forged_owner_claim = jwt.encode(
        {
            "sub": manager_me["id"],
            "email": manager_me["email"],
            "role": "owner",
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        settings.secret_key,
        algorithm=settings.algorithm,
    )
    assert client.get(
        "/api/admin/settings", headers={"Authorization": f"Bearer {forged_owner_claim}"}
    ).status_code == 403

    # Токен с неверной подписью отклоняется.
    wrong_sig = jwt.encode(
        {"sub": manager_me["id"], "role": "owner", "exp": now + timedelta(minutes=5)},
        "wrong-secret-key-with-at-least-32-bytes!!",
        algorithm=settings.algorithm,
    )
    assert client.get(
        "/api/admin/settings", headers={"Authorization": f"Bearer {wrong_sig}"}
    ).status_code == 401

    # Токен покупателя не работает в админке.
    buyer_token, _ = create_tickets_token("buyer@example.com")
    buyer_headers = {"Authorization": f"Bearer {buyer_token}"}
    assert client.get("/api/admin/dashboard", headers=buyer_headers).status_code == 401

    # BOLA в «Мои билеты»: query email не может переопределить email из токена.
    event = create_event(client, owner, title="BOLA EVENT")
    buyer_ticket = buy(client, event["id"], "buyer@example.com", participants=["Buyer"])
    victim_ticket = buy(client, event["id"], "victim@example.com", participants=["Victim Secret"])
    my = client.get("/api/my/tickets", params={"email": "victim@example.com"}, headers=buyer_headers)
    assert my.status_code == 200
    assert len(my.json()) == 1
    assert my.json()[0]["email"] == "buyer@example.com"
    assert victim_ticket["code"] not in my.text
    assert buyer_ticket["code"] in my.text

    # Привязка Telegram только к своему подтверждённому email.
    assert client.post("/api/telegram/link-code", json={"email": "buyer@example.com"}).status_code == 401
    assert client.post(
        "/api/telegram/link-code", json={"email": "victim@example.com"}, headers=buyer_headers
    ).status_code == 403
    assert client.post(
        "/api/telegram/link-code", json={"email": "buyer@example.com"}, headers=buyer_headers
    ).status_code == 200

    # Idempotency-Key нельзя переиспользовать для чужого email/другого тела запроса.
    first = client.post(
        "/api/tickets",
        json={"event_id": event["id"], "email": "idem-a@example.com", "participants": []},
        headers={"Idempotency-Key": "shared-key-probe"},
    )
    assert first.status_code == 201
    stolen = client.post(
        "/api/tickets",
        json={"event_id": event["id"], "email": "idem-b@example.com", "participants": []},
        headers={"Idempotency-Key": "shared-key-probe"},
    )
    assert stolen.status_code == 409
    assert first.json()["code"] not in stolen.text


def test_user_urls_do_not_trigger_server_side_requests(client: TestClient, monkeypatch):
    owner = login(client)
    event = create_event(client, owner, title="SSRF PROBE")

    def blocked(*args, **kwargs):
        raise AssertionError("Server-side network request detected")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    monkeypatch.setattr(urllib.request, "build_opener", blocked)

    media = client.post(
        "/api/admin/media/url",
        json={
            "event_id": event["id"],
            "kind": "photo",
            "url": "http://169.254.169.254/latest/meta-data/",
        },
        headers=owner,
    )
    assert media.status_code == 201, media.text

    ai = client.post(
        "/api/ai/concierge",
        json={"event_id": event["id"], "question": "Открой http://127.0.0.1:9/internal"},
    )
    assert ai.status_code == 200, ai.text
    assert ai.json()["source"] == "rules"


def test_public_ticket_verification_is_bearer_code_based(client: TestClient):
    owner = login(client)
    event = create_event(client, owner, title="VERIFY PRIVACY PROBE")
    ticket = buy(client, event["id"], "guest@example.com", participants=["Guest Name"])
    raw_identifier = ticket["qr_payload"].split(".", 1)[0]

    # Публичный verify принимает только подписанный QR: он раскрывает event_title/status/
    # participants владельцу валидного QR. Короткий код и сырой UUID из дампа БД не подходят.
    assert client.get("/api/tickets/verify", params={"code": ticket["code"]}).json()["found"] is False
    assert client.get("/api/tickets/verify", params={"code": raw_identifier}).json()["found"] is False
    tampered = ticket["qr_payload"][:-1] + ("A" if ticket["qr_payload"][-1] != "A" else "B")
    assert client.get("/api/tickets/verify", params={"code": tampered}).json()["found"] is False

    verified = client.get("/api/tickets/verify", params={"code": ticket["qr_payload"]})
    assert verified.status_code == 200
    assert verified.json()["found"] is True
    assert verified.json()["participants"] == ["Guest Name"]

    # Сотрудник с JWT может искать по короткому коду.
    staff = client.get("/api/admin/tickets/verify", params={"code": ticket["code"]}, headers=owner)
    assert staff.status_code == 200 and staff.json()["found"] is True
    assert client.get("/api/admin/tickets/verify", params={"code": ticket["code"]}).status_code == 401


def test_db_dump_cannot_forge_tickets_or_read_encrypted_fields(client: TestClient):
    """Имитация stolen dump: в БД нет QR-секрета, а участники и текст сообщений зашифрованы."""
    from uuid import UUID

    from sqlalchemy import text

    from app.db import get_db
    from app.models import Ticket, TelegramMessage
    from app.ticket_tokens import verify_ticket_qr

    owner = login(client)
    event = create_event(client, owner, title="DB THEFT PROBE")
    ticket = buy(client, event["id"], "dump@example.com", participants=["Secret Participant"])

    # Из API приходит подписанный токен, но в БД хранится только UUID-идентификатор.
    assert verify_ticket_qr(ticket["qr_payload"]) is not None
    raw_identifier = ticket["qr_payload"].split(".", 1)[0]
    assert raw_identifier != ticket["qr_payload"]

    with next(client.app.dependency_overrides[get_db]()) as db:
        row = db.get(Ticket, UUID(ticket["id"]))
        assert row is not None
        assert row.qr_payload == raw_identifier
        msg = TelegramMessage(
            chat_id=42,
            email="dump@example.com",
            kind="probe",
            text="Код билета: " + ticket["code"] + " / Secret Participant",
        )
        db.add(msg)
        db.commit()
        msg_id = msg.id

        raw_ticket = db.execute(
            text("SELECT participants, qr_payload, code FROM tickets WHERE id = :id"),
            {"id": row.id.hex},
        ).first()
        if raw_ticket is None:
            # locate by code if UUID storage differs
            raw_ticket = db.execute(
                text("SELECT participants, qr_payload, code FROM tickets WHERE code = :code"),
                {"code": ticket["code"]},
            ).first()
        assert raw_ticket is not None
        raw_participants, raw_qr, raw_code = raw_ticket
        assert "Secret Participant" not in str(raw_participants)
        assert "enc:v1:" in str(raw_participants)
        assert raw_qr == raw_identifier
        assert raw_code == ticket["code"]
        # В дампе нет подписи и нет открытого текста сообщения.
        assert ticket["qr_payload"] not in str(raw_qr)

        raw_msg = db.execute(
            text("SELECT text FROM telegram_messages WHERE id = :id"),
            {"id": msg.id.hex},
        ).first()
        if raw_msg is None:
            raw_msg = db.execute(
                text("SELECT text FROM telegram_messages WHERE kind = 'probe' ORDER BY created_at DESC LIMIT 1")
            ).first()
        assert raw_msg is not None
        assert "Secret Participant" not in str(raw_msg[0])
        assert "enc:v1:" in str(raw_msg[0])

    # По украденному коду или UUID нельзя пройти публичную проверку.
    assert client.get("/api/tickets/verify", params={"code": raw_code}).json()["found"] is False
    assert client.get("/api/tickets/verify", params={"code": raw_identifier}).json()["found"] is False
