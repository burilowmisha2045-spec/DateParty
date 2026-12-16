"""stage 3: ticket types, capacity, promo codes, magic-link, telegram, reminders

Revision ID: 0003_stage3
Revises: 0002_stage2
Create Date: 2026-12-15

- events.capacity — общий лимит мест на событие;
- ticket_types — типы билетов (free/paid/early bird: имя, цена, лимит, активность);
- promo_codes — промокоды события (percent/fixed, лимит использований, срок действия);
- tickets.ticket_type_id / ticket_type_name / promo_code / discount / reminder_sent_at;
- telegram_links — связка email ↔ Telegram-чат (подключение по коду через /start);
- telegram_messages — outbox сообщений бота (уведомления с билетом, напоминания).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_stage3"
down_revision: Union[str, Sequence[str], None] = "0002_stage2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("CURRENT_TIMESTAMP")
TICKET_TYPE_FK = "fk_tickets_ticket_type_id_ticket_types"


def upgrade() -> None:
    op.create_table(
        "magic_login_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("code_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_magic_login_codes_email", "magic_login_codes", ["email"], unique=False)

    op.create_table(
        "telegram_links",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
        sa.Column("link_code", sa.String(length=32), nullable=True),
        sa.Column("code_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_telegram_links_email", "telegram_links", ["email"], unique=True)
    op.create_index("ix_telegram_links_link_code", "telegram_links", ["link_code"], unique=True)

    op.create_table(
        "telegram_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("chat_id", sa.BigInteger(), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("sent", sa.Boolean(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_telegram_messages_chat_id", "telegram_messages", ["chat_id"], unique=False)
    op.create_index("ix_telegram_messages_email", "telegram_messages", ["email"], unique=False)

    op.create_table(
        "promo_codes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("discount_type", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=True),
        sa.Column("used_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("event_id", "code", name="uq_promo_codes_event_code"),
    )
    op.create_index("ix_promo_codes_code", "promo_codes", ["code"], unique=False)
    op.create_index("ix_promo_codes_event_id", "promo_codes", ["event_id"], unique=False)

    op.create_table(
        "ticket_types",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("price", sa.Integer(), server_default="0", nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["events.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ticket_types_event_id", "ticket_types", ["event_id"], unique=False)

    with op.batch_alter_table("events", schema=None) as batch_op:
        batch_op.add_column(sa.Column("capacity", sa.Integer(), nullable=True))

    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ticket_type_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("ticket_type_name", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("promo_code", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("discount", sa.Integer(), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index("ix_tickets_ticket_type_id", ["ticket_type_id"], unique=False)
        batch_op.create_foreign_key(
            TICKET_TYPE_FK, "ticket_types", ["ticket_type_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.drop_constraint(TICKET_TYPE_FK, type_="foreignkey")
        batch_op.drop_index("ix_tickets_ticket_type_id")
        batch_op.drop_column("reminder_sent_at")
        batch_op.drop_column("discount")
        batch_op.drop_column("promo_code")
        batch_op.drop_column("ticket_type_name")
        batch_op.drop_column("ticket_type_id")

    with op.batch_alter_table("events", schema=None) as batch_op:
        batch_op.drop_column("capacity")

    op.drop_index("ix_ticket_types_event_id", table_name="ticket_types")
    op.drop_table("ticket_types")
    op.drop_index("ix_promo_codes_event_id", table_name="promo_codes")
    op.drop_index("ix_promo_codes_code", table_name="promo_codes")
    op.drop_table("promo_codes")
    op.drop_index("ix_telegram_messages_email", table_name="telegram_messages")
    op.drop_index("ix_telegram_messages_chat_id", table_name="telegram_messages")
    op.drop_table("telegram_messages")
    op.drop_index("ix_telegram_links_link_code", table_name="telegram_links")
    op.drop_index("ix_telegram_links_email", table_name="telegram_links")
    op.drop_table("telegram_links")
    op.drop_index("ix_magic_login_codes_email", table_name="magic_login_codes")
    op.drop_table("magic_login_codes")
