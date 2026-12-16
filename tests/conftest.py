from __future__ import annotations

import os
import tempfile

os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault("SECRET_KEY", "test-secret-key-with-at-least-32-bytes")
os.environ.setdefault("UPLOAD_DIR", tempfile.mkdtemp(prefix="dp_uploads_"))
os.environ.setdefault("QR_DIR", tempfile.mkdtemp(prefix="dp_qr_"))
os.environ.setdefault("ADMIN_EMAIL", "admin@dateparty.local")
os.environ.setdefault("ADMIN_PASSWORD", "admin123")
os.environ.setdefault("SEED_DEMO_DATA", "true")
os.environ.setdefault("REMINDER_TASK_ENABLED", "false")
os.environ.setdefault("SMTP_HOST", "")
os.environ.setdefault("DEV_AUTH_CODES", "true")
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "")
os.environ.setdefault("TELEGRAM_WEBHOOK_REQUIRE_SECRET", "false")
os.environ.setdefault("TELEGRAM_POLLING_ENABLED", "false")
os.environ.setdefault("TELEGRAM_PROXY_URL", "")
os.environ.setdefault("LLM_API_KEY", "")
os.environ.setdefault("LLM_API_BASE", "https://api.openai.com/v1")
os.environ.setdefault("LLM_MODEL", "gpt-4o-mini")
os.environ.setdefault("LLM_PROXY_URL", "")
os.environ.setdefault("AI_RATE_LIMIT_MAX", "0")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.rate_limit import (  # noqa: E402
    ai_limiter,
    login_limiter,
    magic_limiter,
    magic_verify_limiter,
    ticket_limiter,
    verify_limiter,
)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """in-memory rate limiter живёт в процессе — сбрасываем счётчики перед каждым тестом."""
    limiters = (ticket_limiter, magic_limiter, ai_limiter, login_limiter, magic_verify_limiter, verify_limiter)
    for limiter in limiters:
        limiter.reset()
    yield
    for limiter in limiters:
        limiter.reset()


@pytest.fixture()
def client():
    engine = create_engine(
        settings.database_url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    from app.seed import seed_defaults

    seed_defaults(testing_session)

    def override_get_db():
        with testing_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()
