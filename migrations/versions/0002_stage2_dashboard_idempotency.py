"""stage 2: dashboard (price, views), idempotency, dedup email+event

Revision ID: 0002_stage2
Revises: 0001_initial
Create Date: 2026-12-15

- events.price, events.views — цена билета и счётчик просмотров для выручки/конверсии;
- tickets.price — зафиксированная цена билета;
- uq_tickets_email_event — один билет на пару email + событие;
- idempotency_keys — ключи Idempotency-Key для POST /api/tickets.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0002_stage2"
down_revision: Union[str, Sequence[str], None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "idempotency_keys",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("ticket_code", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )

    with op.batch_alter_table("events", schema=None) as batch_op:
        batch_op.add_column(sa.Column("price", sa.Integer(), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("views", sa.Integer(), server_default="0", nullable=False))

    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.add_column(sa.Column("price", sa.Integer(), server_default="0", nullable=False))
        batch_op.create_unique_constraint("uq_tickets_email_event", ["email", "event_id"])


def downgrade() -> None:
    with op.batch_alter_table("tickets", schema=None) as batch_op:
        batch_op.drop_constraint("uq_tickets_email_event", type_="unique")
        batch_op.drop_column("price")

    with op.batch_alter_table("events", schema=None) as batch_op:
        batch_op.drop_column("views")
        batch_op.drop_column("price")

    op.drop_table("idempotency_keys")
