# План подключения и дальнейшей разработки

Всё, что можно было реализовать в коде, уже сделано. Ниже — что нужно подключить на стороне компании/инфраструктуры.

## 1. Реальный gRPC-сервис билетов

В проекте есть контракт `backend/proto/ticket.proto` и референс-реализация `backend/app/grpc_service.py`.

Что сделать:

1. Узнать адрес действующего сервиса (host:port).
2. Если контракт отличается — заменить `ticket.proto` и перегенерировать стабы:
   ```bash
   cd backend
   python -m grpc_tools.protoc -I proto --python_out=app --grpc_python_out=app proto/ticket.proto
   ```
   (после генерации в `app/ticket_pb2_grpc.py` поправить импорт на `from app import ticket_pb2 as ticket__pb2`).
3. В `.env` указать `GRPC_TARGET=host:port`.
4. Включить строгий режим `TICKET_SERVICE_REQUIRED=true`, чтобы при недоступности сервиса билеты не выдавались с локального fallback.
5. Проверить: Swagger → `POST /api/tickets`, либо `python -m pytest -q tests`.

## 2. Почта

1. Заполнить `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` в `backend/.env`.
2. Проверить отправку: купить тестовый билет и убедиться, что письмо с вложением `ticket-qr.png` приходит.
3. Если почта через API (SendGrid/Mailgun/MSO Graph) — заменить функцию `send_ticket_email` в `app/integrations.py` на HTTP-клиент.
4. Без SMTP письма сохраняются в `backend/emails/*.eml` — это режим разработки.

## 3. База данных и деплой

1. Alembic уже подключён: миграции `0001_initial → 0002_stage2 → 0003_stage3` применяются при старте API; дальше генерировать новые через `alembic revision --autogenerate`.
2. Сменить `SECRET_KEY` и пароль администратора в `.env` (образец — `backend/.env.production.example`).
3. Выключить демо-данные: `SEED_DEMO_DATA=false`.
4. Партнёры/контакты/рекапы заполняются через админку, демо-сид можно удалить.
5. Хранилище файлов: сейчас локальное (`backend/uploads` / Docker-том `uploads_data`). Для Cloud Storage реализовать `save_upload` в `app/storage.py`.
6. CDN/домен, HTTPS, CORS: в `.env` перечислить домены в `CORS_ORIGINS` через запятую.
7. Запуск всего стека одной командой: `docker compose up --build` из корня (см. `README.md`).

## 4. Фронтенд

1. Открывать `index.html` и `admin.html` через веб-сервер (не `file://`), SQL и API на `http://localhost:8000`.
2. Если API на другом адресе — задать `window.DP_API_BASE` до подключения скриптов или `localStorage.setItem('dp_api_base', ...)`.
3. Для прода собрать статику и раздать через Nginx/CDN.

## 5. Что уже закрыто в коде

- ✅ список мероприятий, название компании, рекапы на главной
- ✅ описание + карта OpenStreetMap (по lat/lng) + покупка билета
- ✅ gRPC-запрос с массивом имён → UUID → QR → письмо
- ✅ админка: мероприятия, рекапы (фото/видео), контакты, партнёры, тема
- ✅ ч/б тема + акцент активного мероприятия
- ✅ Dockerfile / docker-compose (PostgreSQL + API + gRPC + Nginx-фронтенд, запуск одной командой)
- ✅ README.md с proto, архитектурным слайдом, сценарием на 90 секунд и чек-листом
- ✅ тесты: `python -m pytest -q tests` (29 passed)
