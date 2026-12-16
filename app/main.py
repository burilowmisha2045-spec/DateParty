from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import init_db
from app.routers import admin, admins, ai, auth, dashboard, my, offers, og, public, telegram
from app.telegram import poll_updates_once, send_due_reminders

log = logging.getLogger("dateparty.main")


async def _reminder_loop() -> None:
    """Фоновая задача: напоминания о событиях за 24 часа (Telegram)."""
    while True:
        try:
            await asyncio.to_thread(send_due_reminders)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder task iteration failed")
        await asyncio.sleep(max(10, settings.reminder_interval_seconds))


async def _telegram_polling_loop() -> None:
    """Long-polling Telegram Bot API (getUpdates) — альтернатива webhook для локального запуска."""
    offset: int | None = None
    log.info("Telegram polling task started")
    while True:
        try:
            handled, offset = await asyncio.to_thread(poll_updates_once, offset)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Telegram polling iteration failed")
            await asyncio.sleep(max(1.0, settings.telegram_poll_interval_seconds))
            continue
        if not handled:
            await asyncio.sleep(max(0.2, settings.telegram_poll_interval_seconds))


def _validate_production_settings() -> None:
    """Fail closed: не даём запустить production с демо-секретами и открытым CORS."""
    if settings.app_env.strip().lower() != "production":
        return
    problems: list[str] = []
    secret = settings.secret_key.strip()
    if len(secret) < 32 or "change" in secret.lower() or secret.lower().startswith("dev-"):
        problems.append("SECRET_KEY is weak/default")
    if settings.admin_password in {"", "admin123", "manager123"} or "change" in settings.admin_password.lower():
        problems.append("ADMIN_PASSWORD is weak/default")
    if any(origin.strip() == "*" for origin in settings.cors_origins.split(",")):
        problems.append("CORS_ORIGINS contains wildcard")
    if settings.dev_auth_codes:
        problems.append("DEV_AUTH_CODES must be false")
    if settings.seed_demo_data:
        problems.append("SEED_DEMO_DATA must be false")
    if settings.docs_enabled:
        problems.append("DOCS_ENABLED must be false")
    for label, value in (
        ("QR_SIGNING_KEY", settings.qr_signing_key),
        ("FIELD_ENCRYPTION_KEY", settings.field_encryption_key),
    ):
        if value and (len(value) < 32 or "change" in value.lower() or value.lower().startswith("dev-")):
            problems.append(f"{label} is weak/default")
    if not settings.telegram_webhook_require_secret:
        problems.append("TELEGRAM_WEBHOOK_REQUIRE_SECRET must be true")
    if problems:
        raise RuntimeError("Insecure production configuration: " + "; ".join(problems))


@asynccontextmanager
async def lifespan(app: FastAPI):
    _validate_production_settings()
    init_db()
    reminder_task = None
    polling_task = None
    if settings.reminder_task_enabled:
        reminder_task = asyncio.create_task(_reminder_loop())
    if settings.telegram_polling_enabled and settings.telegram_configured:
        polling_task = asyncio.create_task(_telegram_polling_loop())
    try:
        yield
    finally:
        for task in (reminder_task, polling_task):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task


app = FastAPI(
    title="Date Party API",
    description=(
        "REST API for the Date Party public site, admin panel, Telegram bot and AI concierge. "
        "Демо-доступы и сценарий: README.md в корне проекта."
    ),
    version="1.1.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    # Bearer-токены не требуют cookie; не разрешаем credentials, чтобы не открывать CSRF-поверхность.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    """Базовые security headers для API и запрет кэширования чувствительных ответов."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'none'")
    if request.headers.get("x-forwarded-proto", "").lower() == "https" or request.url.scheme == "https":
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    sensitive_prefixes = ("/api/auth", "/api/my", "/api/tickets", "/api/telegram", "/api/admin")
    if request.url.path.startswith(sensitive_prefixes):
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


settings.upload_path.mkdir(parents=True, exist_ok=True)
app.mount(settings.public_upload_prefix, StaticFiles(directory=settings.upload_path), name="uploads")

app.include_router(auth.router)
app.include_router(public.router)
app.include_router(admin.router)
app.include_router(admins.router)
app.include_router(dashboard.router)
app.include_router(offers.router)
app.include_router(my.router)
app.include_router(telegram.router)
app.include_router(ai.router)
app.include_router(og.router)


@app.get("/health", tags=["system"])
def health():
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse(url="/docs" if settings.docs_enabled else "/health")
