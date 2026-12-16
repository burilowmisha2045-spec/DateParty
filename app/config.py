from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # production включает fail-closed проверки небезопасных дефолтов при старте.
    app_env: str = "production"
    # Swagger/OpenAPI по умолчанию выключены: документация не должна быть публичной в production.
    # Включить локально: DOCS_ENABLED=true.
    docs_enabled: bool = False

    database_url: str = "postgresql+psycopg://dateparty:dateparty@localhost:5432/dateparty"
    secret_key: str = "dev-secret-change-me"
    # Ключ подписи QR-токенов. Если пуст — используется производный от SECRET_KEY.
    # Для production лучше задать отдельный длинный случайный ключ.
    qr_signing_key: str = ""
    # Ключ шифрования чувствительных полей БД (AES-256-GCM). Если пуст — производный от SECRET_KEY.
    field_encryption_key: str = ""
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    admin_email: str = "admin@dateparty.local"
    admin_password: str = "admin123"
    admin_role: str = "owner"
    seed_demo_data: bool = True
    # Демо-менеджер (роль manager) создаётся только вместе с демо-данными.
    manager_email: str = "manager@dateparty.local"
    manager_password: str = "manager123"

    # Rate limit на POST /api/tickets (in-memory, скользящее окно по IP).
    rate_limit_tickets_max: int = 5
    rate_limit_tickets_window_seconds: int = 60
    rate_limit_trust_forwarded_for: bool = False

    # Rate limit на вход/проверку кодов. Ключ — IP + email, чтобы не блокировать всех за одним прокси.
    login_rate_limit_max: int = 10
    login_rate_limit_window_seconds: int = 15 * 60
    magic_verify_rate_limit_max: int = 10
    magic_verify_rate_limit_window_seconds: int = 15 * 60
    verify_rate_limit_max: int = 60
    verify_rate_limit_window_seconds: int = 60

    # «Мои билеты»: magic-link код на почту + rate limit на запрос кода.
    magic_code_ttl_minutes: int = 15
    magic_rate_limit_max: int = 5
    magic_rate_limit_window_seconds: int = 60
    my_tokens_expire_minutes: int = 60 * 24 * 7
    # Возвращать код входа в ответе API можно только для локальной демонстрации.
    # В production должно быть false; при SMTP_HOST="" вход по почте работать не будет.
    dev_auth_codes: bool = False

    # Telegram-бот: уведомления с билетом (webhook /api/telegram/webhook) и напоминания за 24 часа.
    # Если TELEGRAM_BOT_TOKEN пуст, сообщения только пишутся в outbox (telegram_messages).
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""
    telegram_webhook_secret: str = ""
    # В production webhook без секрета должен быть недоступен. В тестах можно явно отключить.
    telegram_webhook_require_secret: bool = True
    # Long-polling (getUpdates) — альтернатива webhook для локального запуска без публичного HTTPS.
    # Включайте только что-то одно: либо polling, либо webhook (иначе Telegram вернёт 409 Conflict).
    telegram_polling_enabled: bool = False
    telegram_poll_interval_seconds: float = 1.0
    telegram_poll_timeout_seconds: int = 10
    # Необязательный прокси для исходящих запросов к api.telegram.org (например, http://127.0.0.1:2080).
    telegram_proxy_url: str = ""
    reminder_task_enabled: bool = True
    reminder_interval_seconds: int = 300
    reminder_lead_hours: float = 24.0

    # AI-консьерж события (LLM): любой OpenAI-совместимый /chat/completions (OpenAI, OpenRouter, Groq, Ollama...).
    # Без ключа (и без локального base URL) отвечает детерминированный fallback на правилах из данных события.
    llm_api_base: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = 12.0
    llm_max_tokens: int = 220
    llm_temperature: float = 0.4
    llm_proxy_url: str = ""
    ai_rate_limit_max: int = 20
    ai_rate_limit_window_seconds: int = 60

    upload_dir: str = "uploads"
    public_upload_prefix: str = "/uploads"
    qr_dir: str = "qr_codes"
    max_upload_mb: int = 10
    # Явный allowlist. Для production укажите свой домен; "*" не использовать.
    cors_origins: str = (
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:8080,http://127.0.0.1:8080"
    )

    grpc_target: str = "localhost:50051"
    grpc_timeout_seconds: float = 5.0
    ticket_service_required: bool = False
    qr_service_url: str = ""
    email_service_url: str = ""
    storage_backend: str = "local"

    # Email (SMTP). When SMTP_HOST is empty, an .eml is written to EMAIL_OUT_DIR
    # so the flow still works in local development without a mail server.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "tickets@dateparty.local"
    smtp_use_tls: bool = True
    email_out_dir: str = "emails"

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        if not path.is_absolute():
            path = Path(__file__).resolve().parent.parent / path
        return path

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host)

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token)

    @property
    def llm_configured(self) -> bool:
        """LLM готов к вызову: есть base+model и либо ключ, либо не-OpenAI base (например, локальная Ollama)."""
        if not self.llm_api_base or not self.llm_model:
            return False
        if self.llm_api_key:
            return True
        return "api.openai.com" not in self.llm_api_base

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
