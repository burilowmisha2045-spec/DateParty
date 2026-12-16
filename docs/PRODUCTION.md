# Production-запуск и эксплуатация Date Party

Документ для реального развёртывания на сервере. Для загрузки исходников в Space живой сервер не нужен — используйте `README.md` и `scripts/package_submission.py`.

## 1. Что должно быть на сервере

- Linux VPS с Docker Engine и Docker Compose v2;
- домен и HTTPS-терминация на внешнем reverse-proxy (Caddy/Traefik/nginx с Let's Encrypt), который проксирует на `127.0.0.1:8080`;
- исходящий доступ к SMTP (и, если включён Telegram webhook, публичный HTTPS);
- отдельный каталог для зашифрованных бэкапов вне диска с БД (или объектное хранилище с шифрованием).

Nginx внутри compose слушает только `127.0.0.1:8080`; порты API, PostgreSQL и gRPC наружу не публикуются.

## 2. Первый запуск

```bash
cp .env.production.example .env
# отредактируйте .env: домен, SECRET_KEY, QR_SIGNING_KEY, FIELD_ENCRYPTION_KEY,
# POSTGRES_PASSWORD, ADMIN_EMAIL/ADMIN_PASSWORD, SMTP, Telegram, LLM.
python -c "import secrets; print(secrets.token_urlsafe(48))"  # отдельно для каждого ключа
docker compose up -d --build
docker compose ps
curl -fsS http://127.0.0.1:8080/health
```

Что проверяет self-check при старте (`APP_ENV=production`):

- `SECRET_KEY`, `ADMIN_PASSWORD`, `QR_SIGNING_KEY`, `FIELD_ENCRYPTION_KEY` не дефолтные и достаточно длинные;
- `CORS_ORIGINS` не содержит `*`;
- `DEV_AUTH_CODES=false`, `SEED_DEMO_DATA=false`, `DOCS_ENABLED=false`;
- `TELEGRAM_WEBHOOK_REQUIRE_SECRET=true`.

При нарушении приложение не стартует. `DOCS_ENABLED=false` отключает `/docs`, `/redoc`, `/openapi.json`.

Миграции Alembic применяются автоматически при старте API (`init_db()` → `run_migrations()`). Ручной вариант:

```bash
docker compose exec api python -m alembic -c alembic.ini upgrade head
```

Если PostgreSQL уже создан старым `docker-compose` с паролем `dateparty`, смена `POSTGRES_PASSWORD` в `.env` не изменит пароль существующего volume. Для чистого сервера используйте новый volume; для существующего — смените пароль через `ALTER USER` и перезапустите стек.

## 3. Проверка после деплоя

```bash
# health API/web
curl -fsS http://127.0.0.1:8080/health

# документация закрыта (ожидается 404)
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/docs
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/openapi.json

# security headers/CSP (ожидаются X-Content-Type-Options, X-Frame-Options, CSP)
curl -sI http://127.0.0.1:8080/ | grep -iE 'content-security-policy|x-content-type|x-frame|referrer-policy'

# публичный сценарий: событие и загрузка
curl -fsS http://127.0.0.1:8080/api/events | head -c 300
```

Вручную в браузере/с телефона: открыть `event.html`, купить тестовый билет, убедиться, что `/uploads/...` и QR отображаются, проверить `checkin.html` под менеджером, посмотреть дашборд.

## 4. Бэкапы и восстановление

Скрипты используют `docker compose` из корня проекта:

```bash
# обычный дамп custom-format в ./backups
python scripts/backup_db.py

# шифрованный бэкап через GPG (рекомендуется в production)
BACKUP_GPG_RECIPIENT=ops@example.com python scripts/backup_db.py

# пример cron: каждый день в 03:15, хранить 14 дней
15 3 * * * cd /opt/dateparty && BACKUP_GPG_RECIPIENT=ops@example.com /usr/bin/python3 scripts/backup_db.py >> /var/log/dateparty-backup.log 2>&1
```

Проверяйте восстановление минимум раз в месяц на тестовом стенде:

```bash
python scripts/restore_db.py backups/dateparty-YYYYMMDDTHHMMSSZ.dump.gpg --yes
```

`restore_db.py` останавливает API, делает `pg_restore --clean --if-exists --no-owner`, затем поднимает API обратно. Это перезаписывает БД — не запускайте на рабочем стенде без подтверждённой копии.

Бэкапы содержат персональные данные и хеши паролей: храните их зашифрованными, ограничьте доступ и не кладите в репозиторий/архив поставки. Диск/volume PostgreSQL и каталог бэкапов должны быть зашифрованы на уровне инфраструктуры.

## 5. Ключи и секреты

- `SECRET_KEY` — JWT и производные ключи, если отдельные не заданы;
- `QR_SIGNING_KEY` — HMAC-подпись QR-токенов; смена ломает старые QR (их нужно перевыпустить);
- `FIELD_ENCRYPTION_KEY` — AES-256-GCM для `tickets.participants` и текстов Telegram; смена без перешифрования сделает старые значения нечитаемыми;
- `POSTGRES_PASSWORD` — уникальный URL-безопасный пароль;
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`, SMTP/LLM-ключи — не коммитить.

Храните секреты в секрет-хранилище/KMS или минимум в `.env` с правами `600`, не в БД и не в бэкапах. Реальный `.env` в поставку не входит.

## 6. Сеть, TLS и логи

- Внешний reverse-proxy терминирует TLS и добавляет HSTS; внутренний nginx получает HTTP на `127.0.0.1:8080`.
- В `nginx.conf` для `/api/tickets/` отключён `access_log`, чтобы QR-токены и коды не писались в access-логи. Не включайте логирование query string для этих путей.
- Rate limit сейчас in-memory на процесс. Для нескольких инстансов API нужен общий Redis-лимитер; для одного сервера это допустимо.
- `CORS_ORIGINS` — только реальные HTTPS-домены фронтенда.

## 7. Что остаётся сделать перед публичным production

- заменить дефолтные пароли и перевыпустить Telegram-токен, если он где-то засветился;
- проверить `docker compose config` и реальные заголовки из внешнего контура;
- настроить мониторинг `/health`, логов и свободного места на диске;
- продумать шифрование email/chat_id (blind index) и ротацию ключей, если требования по PII высокие;
- проверить резервное копирование и восстановление на отдельном стенде.

## 8. Известные ограничения окружения разработки

В локальной среде, где готовился проект, отсутствовали Docker/nginx/Node. Поэтому статическая конфигурация Compose/Nginx проверена кодом и тестами TestClient, но реальный `docker compose up`, `trivy image`, `nginx -t` и браузерная проверка CSP должны быть выполнены на сервере или в CI с Docker.
