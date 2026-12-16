"""Alembic environment for Date Party backend.

URL берётся из настроек приложения (backend/.env / переменная DATABASE_URL).
При запуске из кода (app.db.run_migrations) используется уже открытое соединение
из config.attributes["connection"].
"""
from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import settings
from app.db import Base
from app import models  # noqa: F401 - регистрирует таблицы в Base.metadata

config = context.config

if config.config_file_name is not None:
    # Не отключаем уже настроенные логгеры приложения (uvicorn/pytest).
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _configure(connection=None, url: str | None = None, **extra) -> None:
    context.configure(
        connection=connection,
        url=url,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        render_as_batch=(connection.dialect.name == "sqlite") if connection is not None
        else bool(url and url.startswith("sqlite")),
        **extra,
    )


def run_migrations_offline() -> None:
    url = settings.database_url
    _configure(url=url, literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def _run_with_connection(connection) -> None:
    _configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Соединение передано из приложения (app.db.run_migrations).
    connection = config.attributes.get("connection")
    if connection is not None:
        _run_with_connection(connection)
        return

    connectable = create_engine(settings.database_url, poolclass=pool.NullPool)
    with connectable.connect() as connection:
        _run_with_connection(connection)
    connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
