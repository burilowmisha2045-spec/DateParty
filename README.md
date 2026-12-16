# Date Party — Backend (FastAPI + PostgreSQL + gRPC)

REST API для `index.html` и `admin.html`. Реализованы все требования ТЗ: публичные страницы, админка, покупка билета через gRPC, QR из UUID, отправка QR на email, карта, видео-рекапы и темы.

## Запуск (локально)

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt  # runtime + pytest/httpx/pip-audit; для Docker достаточно requirements.txt
copy .env.example .env             # Linux/macOS: cp .env.example .env
docker compose up -d db            # PostgreSQL 16 на localhost:5432
```

В двух терминалах:

```bash
# 1) gRPC-сервис выдачи билетов (реализация контракта)
python -m app.grpc_service

# 2) REST API
uvicorn app.main:app --reload --port 8000
```

Swagger UI: <http://localhost:8000/docs> (требует `DOCS_ENABLED=true`; в dev `backend/.env.example` включено, по умолчанию и в production — выключено), health-check: <http://localhost:8000/health>.

Или всё через Docker (из корня проекта — поднимает PostgreSQL, gRPC, API и Nginx с фронтендом):

```bash
cd ..
docker compose up --build
```

Сайт: <http://localhost:8080>, Swagger: <http://localhost:8080/docs> (только при `DOCS_ENABLED=true`), API напрямую: <http://localhost:8000/docs>.
Подробности, proto, архитектурный слайд и сценарий демо — в корневом `README.md`.

## gRPC-контракт

`proto/ticket.proto`:

- `IssueTicket(IssueTicketRequest)` принимает `event_id`, `event_title`, `email` и **массив имён** `participants`;
- `IssueTicketResponse` возвращает **UUID билета**.

Клиент: `app/integrations.py::issue_ticket_via_grpc`. Референс-сервис: `app/grpc_service.py`.

Цепочка покупки билета (`POST /api/tickets`):

1. gRPC-запрос с массивом имён → UUID из ответа;
2. QR генерируется **из этого UUID** (`qrcode`);
3. QR PNG вкладывается в письмо и отправляется через SMTP (или сохраняется как `.eml` в `EMAIL_OUT_DIR`, если SMTP не настроен).

> `TICKET_SERVICE_REQUIRED=true` запрещает локальный fallback: если gRPC недоступен, покупка билета вернёт ошибку.

### Одноразовые QR

После покупки PNG билета сохраняется в `QR_DIR` (по умолчанию `backend/qr_codes/<КОД>.png`).
Успешный `POST /api/admin/tickets/{code}/check-in` атомарно переводит билет в `checked_in` и удаляет его QR из папки;
повторный вход → `409`. Отмена билета и удаление события также удаляют файлы QR, восстановление (`/reinstate`) — создаёт заново.

## Email

Настройте в `.env`:

```env
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=...
SMTP_PASSWORD=...
SMTP_FROM=tickets@dateparty.local
SMTP_USE_TLS=true
```

Без SMTP письмо сохраняется в `backend/emails/<code>.eml` — удобно для разработки.

## Карта и рекапы

- `events.latitude` / `events.longitude` задаются в админке; на странице события отображается iframe OpenStreetMap.
- `POST /api/recaps` принимает `image` и `video_url`; `/api/recaps` возвращает `media[]` с фото и видео. Видео отображается на главной (YouTube / mp4).

## Тема

`site_settings` хранит `bg`, `text`, `accent`. Публичная страница применяет общую тему и перекрашивает акцент под `event.accent`, когда открыто модальное окно мероприятия.

## База данных

| Таблица | Назначение |
|---|---|
| `events` | Мероприятия (включая рекапы через `kind`) |
| `event_media` | Фото, видео и рекапы |
| `tickets` | Билеты: email, участники, UUID в `qr_payload`, QR |
| `partners`, `contacts` | Партнёры и соцсети |
| `admins` | Администраторы |
| `site_settings` | Тема сайта |

## API

### Публичные
`GET /api/events`, `GET /api/events/{id}`, `POST /api/events/{id}/view`, `POST /api/tickets`, `GET /api/tickets/verify`, `GET /api/recaps`, `GET /api/partners`, `GET /api/contacts`, `GET /api/settings`.

### Админ (Bearer token)
`POST /api/auth/login`, `GET /api/auth/me`, CRUD `/api/admin/events`, `/api/admin/media`, `/api/admin/media/url`, `/api/admin/partners`, `/api/admin/contacts`, `/api/admin/recaps`, `GET/PUT /api/admin/settings`, `/api/admin/tickets` (+ `check-in`, `cancel`, `reinstate`), `/api/admin/dashboard`, `/api/admin/dashboard/guests`, `/api/admin/dashboard/export.csv`, `/api/admin/admins`.

## Этап 2

### Идемпотентность и дедуп
- `POST /api/tickets` принимает заголовок `Idempotency-Key` (до 128 символов; ключи хранятся в таблице `idempotency_keys`).
  Повтор с тем же ключом и тем же телом возвращает тот же билет: `200`, заголовок `Idempotent-Replayed: true`.
  Тот же ключ с другим телом → `409`.
- Дедуп `email + event`: один билет на пару (уникальный индекс `uq_tickets_email_event`, email нормализуется к нижнему регистру).
  Повторная покупка **не возвращает** существующий QR (`409`): владелец открывает билет после подтверждения email в «Моих билетах». Это закрывает кражу чужого билета по email.

### Rate limit
- In-memory скользящий лимитер (`app/rate_limit.py`) на `POST /api/tickets` по IP.
  Настройки: `RATE_LIMIT_TICKETS_MAX` (по умолчанию 5), `RATE_LIMIT_TICKETS_WINDOW_SECONDS` (60), `RATE_LIMIT_TRUST_FORWARDED_FOR=false`.
  При превышении — `429` с заголовком `Retry-After`.

### Роли `owner` / `manager`
- `owner` (и устаревшая роль `admin`) — полный доступ.
- `manager` — события, билеты, медиа/рекапы, дашборд и экспорт CSV; `403` на настройки, партнёров, контакты и `/api/admin/admins`.
- Управление пользователями: `GET/POST /api/admin/admins`, `PUT/DELETE /api/admin/admins/{id}` (только owner). Нельзя разжаловать/отключить/удалить самого себя или последнего активного owner.
- При `SEED_DEMO_DATA=true` создаётся демо-менеджер `manager@dateparty.local / manager123` (меняется через `MANAGER_EMAIL` / `MANAGER_PASSWORD`).

### Дашборд
- `GET /api/admin/dashboard` — итоги и статистика по событиям: просмотры, продано, вошло, гости, выручка, конверсия (билеты/просмотры), посещаемость (вошло/продано).
- Выручка считается по цене, зафиксированной в билете при покупке (`tickets.price`), берётся из `events.price` (задаётся в админке, 0 = бесплатно). Отменённые билеты не учитываются.
- `GET /api/admin/dashboard/guests?event_id=&status=&q=` — список гостей.
- `GET /api/admin/dashboard/export.csv?event_id=&status=&q=` — экспорт гостей в CSV (UTF-8 BOM, `;`, открывается в Excel).
- Просмотры: `GET /api/events/{id}` и `POST /api/events/{id}/view` (вызывается при клике по карточке на сайте).

### Alembic
- Схема БД ведётся миграциями в `backend/migrations/versions`: `0001_initial` (базовая схема), `0002_stage2` (цена, просмотры, идемпотентность, дедуп).
- `init_db()` при старте API выполняет `alembic upgrade head` (вместо `create_all`), затем сид.
- Вручную: `python -m alembic upgrade head`, `python -m alembic current`, `python -m alembic revision --autogenerate -m "..."`.
- Если БД была создана старым `create_all` (без `alembic_version`), один раз выполните `python -m alembic stamp 0001_initial`, затем `python -m alembic upgrade head`.
- Production-конфиг: `backend/.env.production.example` (PostgreSQL, `SEED_DEMO_DATA=false`, `TICKET_SERVICE_REQUIRED=true`, CORS, SMTP, rate limit).

## Этап 3

### Типы билетов и лимит мест
- `events.capacity` — общий лимит мест (`NULL` = без лимита). В `EventOut` добавлены `capacity`, `sold`, `remaining`, `ticket_types`.
- `POST/PUT/DELETE /api/admin/ticket-types` (staff: owner/manager) — CRUD типов билетов события:
  `name`, `description`, `price` (0 = бесплатно), `quantity` (`NULL` = без лимита), `is_active`, `sort_order`.
- Если у события есть активные типы, `ticket_type_id` в `POST /api/tickets` обязателен (`400`); без типов работает старая цена `events.price`.
- Проверка остатков при покупке: общий лимит события и лимит типа → `409`; покупка сериализуется блокировкой `SELECT … FOR UPDATE` на событие (PostgreSQL).
- Удаление типа обнуляет `tickets.ticket_type_id`, но сохраняет снимок названия `tickets.ticket_type_name`.

### Промокоды
- `GET/POST/PUT/DELETE /api/admin/promo-codes` (staff), `GET /api/admin/promo-codes?event_id=`.
  Поля: `code` (уникален в рамках события), `discount_type` (`percent` / `fixed`), `value`, `max_uses`, `used_count`, `is_active`, `valid_until`.
- `POST /api/promo-codes/validate` — публичная проверка: `{event_id, code, ticket_type_id}` → `{valid, message, base_price, discount, final_price}`.
- При покупке невалидный/просроченный/исчерпанный/выключенный промокод → `400` с понятным `detail`.
  Скидка фиксируется в билете: `tickets.promo_code`, `tickets.discount`, итоговая цена — `tickets.price`; `used_count` увеличивается.

### «Мои билеты» (magic-link по email)
- `POST /api/my/request-code` `{email}` — создаёт одноразовый 6-значный код на 15 минут (`MAGIC_CODE_TTL_MINUTES`), хранит только SHA-256-хеш в `magic_login_codes`, отправляет письмо. Если для email нет билетов, ответ не раскрывает это. Rate limit: `MAGIC_RATE_LIMIT_MAX` / окно (`magic_limiter`), при превышении `429`.
  В локальной демонстрации при `DEV_AUTH_CODES=true` и пустом SMTP код возвращается в `dev_code` (письмо при этом сохраняется в `.eml`). В production флаг должен быть `false`.
- `POST /api/my/verify-code` `{email, code}` → JWT с `typ="tickets_access"` (срок `MY_TOKENS_EXPIRE_MINUTES`). Код одноразовый; новый запрос гасит старые. На проверку кода действует отдельный rate limit по IP+email.
- `GET /api/my/tickets` (Bearer с `typ="tickets_access"`) → билеты покупателя с `qr_data_url` в цвете события и `calendar_url`.
  Админский токен не подходит для `/api/my/*`, а токен покупателя не подходит для `/api/admin/*` (`401`).

### Календарь (.ics)
- `GET /api/tickets/{code}/calendar.ics` — файл `text/calendar` (floating local time, `DTEND` = старт + 3 часа, напоминание `VALARM` за 2 часа).
  Код билета — capability. Если у события нет даты — `404`.

### OG-карточка и шаринг
- `GET /og/event/{id}` — HTML с `og:title`, `og:description`, `og:url`, `og:image`, `twitter:card` (абсолютные URL через `request.base_url`).
- `GET /og/event/{id}/card.svg` — генерируемая SVG-обложка 1200×630 в палитре события (`events.accent`).
- В `event.html`: кнопки «Пригласить друга» — Telegram, WhatsApp, VK и копирование ссылки (`?ref=`).

### Branded QR
- `generate_qr_data_url(payload, color)` и `generate_qr_png(payload, color)` рисуют модули QR цветом `events.accent` (фон белый);
  так же окрашиваются PNG в `QR_DIR`, вложение письма и фото в Telegram.

### Telegram-бот и напоминания
- `POST /api/telegram/link-code` `{email}` → код привязки (15 минут) + `deep_link` (`https://t.me/<TELEGRAM_BOT_USERNAME>?start=<code>`). Требуется Bearer JWT «Моих билетов»; email в теле должен совпасть с подтверждённым email (`401/403`).
- `POST /api/telegram/webhook` — webhook Bot API. При `TELEGRAM_WEBHOOK_REQUIRE_SECRET=true` пустой секрет → `503`, неверный `X-Telegram-Bot-Api-Secret-Token` → `403`.
  Команда `/start <code>` привязывает `chat_id` к email (таблица `telegram_links`) и присылает все билеты email с QR; новые покупки привязанного email тоже приходят в чат.
- Long-polling: при `TELEGRAM_POLLING_ENABLED=true` и заданном токене фоновая задача в `lifespan` раз в `TELEGRAM_POLL_INTERVAL_SECONDS` вызывает `getUpdates` (таймаут `TELEGRAM_POLL_TIMEOUT_SECONDS`) и обрабатывает update'ы той же функцией `handle_webhook_update` — webhook и публичный HTTPS для локального запуска не нужны. Используйте что-то одно: polling или webhook (иначе Telegram вернёт `409 Conflict`).
- Отправка идёт через Bot API (`urllib`) при заданном `TELEGRAM_BOT_TOKEN`; без токена сообщения только пишутся в outbox `telegram_messages`. Если `api.telegram.org` недоступен напрямую, задайте `TELEGRAM_PROXY_URL` (адрес локального или корпоративного прокси).
- В проекте бот `@PARTY1238_bot` уже настроен через polling в `backend/.env` и корневом `.env` (эти файлы не коммитятся).
- Напоминание за 24 часа: фоновая asyncio-задача в `lifespan` (`REMINDER_TASK_ENABLED`, `REMINDER_INTERVAL_SECONDS`, `REMINDER_LEAD_HOURS`),
  функция `app.telegram.send_due_reminders(session_factory, now)` выбирает билеты `issued` на события в окне `[now; now + lead]`, шлёт напоминание один раз (`tickets.reminder_sent_at`).

### AI-консьерж события (Этап 4)
- `POST /api/ai/concierge` `{event_id, question}` → `{answer, source: "llm" | "rules", model}`; публичный эндпоинт с rate limit `AI_RATE_LIMIT_MAX` / `AI_RATE_LIMIT_WINDOW_SECONDS` по IP (`429` + `Retry-After`).
- `app/llm.py`: сжатый контекст события (до 700 символов описания, тарифы, остатки) + вопрос, без истории чата; `LLM_MAX_TOKENS`, `LLM_TEMPERATURE`, `LLM_TIMEOUT_SECONDS`.
- Любой OpenAI-совместимый `/chat/completions` (`LLM_API_BASE`, `LLM_API_KEY`, `LLM_MODEL`), включая локальную Ollama без ключа. При пустом ключе, ошибке, таймауте или невалидном ответе — детерминированные правила по данным события (0 токенов, без внешних запросов).
- `LLM_PROXY_URL` — необязательный прокси для исходящего LLM-запроса.
- На `event.html`: блок «Спроси у AI» с готовыми вопросами и badge источника ответа; рядом добавлен обратный отсчёт до старта события.

### Таблицы и миграция
- Миграция `0003_stage3` (`revision 0003_stage3`, `down_revision 0002_stage2`): `ticket_types`, `promo_codes`, `magic_login_codes`,
  `telegram_links`, `telegram_messages`; новые колонки `events.capacity`, `tickets.ticket_type_id/ticket_type_name/promo_code/discount/reminder_sent_at`.
- CSV экспорт гостей дополнен колонками «Скидка, руб.», «Тип билета», «Промокод» (после «Цена, руб.»).

## Тесты

```bash
python -m pytest -q tests
```

Тесты используют SQLite in-memory и проверяют публичные чтения, gRPC-fallback билета, логин, CRUD, загрузку файла, рекапы, настройки, одноразовые QR, идемпотентность, дедуп email+event, rate limit, роли owner/manager, дашборд/CSV, Alembic-миграции, Этап 3 (типы билетов и лимит мест, промокоды, «Мои билеты» (magic-link, rate limit), `.ics`, OG HTML/SVG, branded QR, Telegram link/webhook/polling/outbox, напоминания за 24 часа), а также AI-консьерж (локальный fallback, LLM-путь с моком, валидация, 404, rate limit). Фоновая задача напоминаний и Telegram polling в тестах отключены.

Текущий прогон: **50 passed**. Полный прогон — около 160–180 секунд (зависит от машины). См. также `tests/test_appsec_probe.py`: динамические security-пробы и проверка сценария «украли дамп БД». Аудит зависимостей: `python -m pip_audit -r requirements.txt --strict` (0 известных уязвимостей).
