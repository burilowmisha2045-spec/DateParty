from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.db import Base, TimestampMixin
from app.field_crypto import EncryptedJSON, EncryptedText


class UUIDType(Uuid):
    """UUID column that uses native UUID on PostgreSQL and CHAR(32) on SQLite."""

    def __init__(self) -> None:
        super().__init__(as_uuid=True)


def uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(UUIDType(), primary_key=True, default=uuid.uuid4)


class EventKind(str, enum.Enum):
    event = "event"
    recap = "recap"


class MediaKind(str, enum.Enum):
    photo = "photo"
    video = "video"
    recap = "recap"


class TicketStatus(str, enum.Enum):
    prepared = "prepared"
    issued = "issued"
    checked_in = "checked_in"
    cancelled = "cancelled"


class Admin(Base, TimestampMixin):
    """Administrator accounts. No FK links by design of the ER scheme."""

    __tablename__ = "admins"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(32), default="admin")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Event(Base, TimestampMixin):
    __tablename__ = "events"

    id: Mapped[uuid.UUID] = uuid_pk()
    title: Mapped[str] = mapped_column(String(255))
    date_label: Mapped[str | None] = mapped_column(String(120))
    date: Mapped[datetime | None] = mapped_column()
    place: Mapped[str | None] = mapped_column(String(255))
    address: Mapped[str | None] = mapped_column(String(255))
    latitude: Mapped[float | None] = mapped_column()
    longitude: Mapped[float | None] = mapped_column()
    image: Mapped[str | None] = mapped_column(Text)
    accent: Mapped[str | None] = mapped_column(String(16))
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="soon")
    published: Mapped[bool] = mapped_column(Boolean, default=True)
    kind: Mapped[EventKind] = mapped_column(Enum(EventKind), default=EventKind.event, index=True)
    # Цена билета в рублях (0 = бесплатно) и счётчик просмотров для конверсии в дашборде.
    # price используется как цена по умолчанию для событий без типов билетов (legacy).
    price: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    views: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Общий лимит мест на событие (None = без лимита).
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)

    media: Mapped[list["EventMedia"]] = relationship(
        back_populates="event", cascade="all, delete-orphan", lazy="selectin"
    )
    tickets: Mapped[list["Ticket"]] = relationship(back_populates="event", lazy="selectin")
    ticket_types: Mapped[list["TicketType"]] = relationship(
        back_populates="event",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="TicketType.sort_order, TicketType.created_at",
    )

    @property
    def sold(self) -> int:
        """Продано билетов (все, кроме отменённых)."""
        return sum(1 for t in self.tickets if t.status != TicketStatus.cancelled)

    @property
    def remaining(self) -> int | None:
        """Остаток мест на событии (None — если лимит не задан)."""
        if self.capacity is None:
            return None
        return max(self.capacity - self.sold, 0)


class TicketType(Base, TimestampMixin):
    """Тип билета: free (price=0), paid, early bird (ограниченное quantity) и т.п."""

    __tablename__ = "ticket_types"

    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(String(255))
    price: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Лимит билетов этого типа (None = без отдельного лимита, действует только capacity события).
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    event: Mapped[Event] = relationship(back_populates="ticket_types")

    @property
    def sold(self) -> int:
        event = self.event
        return sum(
            1
            for t in event.tickets
            if t.ticket_type_id == self.id and t.status != TicketStatus.cancelled
        )

    @property
    def remaining(self) -> int | None:
        if self.quantity is None:
            return None
        return max(self.quantity - self.sold, 0)


class PromoCode(Base, TimestampMixin):
    """Промокод события: скидка percent (%) или fixed (руб.)."""

    __tablename__ = "promo_codes"
    __table_args__ = (UniqueConstraint("event_id", "code", name="uq_promo_codes_event_code"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    code: Mapped[str] = mapped_column(String(64), index=True)
    discount_type: Mapped[str] = mapped_column(String(16), default="percent")
    value: Mapped[int] = mapped_column(Integer, default=0)
    max_uses: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventMedia(Base, TimestampMixin):
    """Photos and videos: events.id (1) -> event_media.event_id (N).

    kind='recap' implements the second relation: events.id (1) -> recap -> (N) event_media.event_id.
    """

    __tablename__ = "event_media"

    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[MediaKind] = mapped_column(Enum(MediaKind), default=MediaKind.photo, index=True)
    url: Mapped[str] = mapped_column(Text)
    caption: Mapped[str | None] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    event: Mapped[Event] = relationship(back_populates="media")


class Ticket(Base, TimestampMixin):
    """events.id (1) -> tickets.event_id (N)."""

    __tablename__ = "tickets"
    __table_args__ = (
        UniqueConstraint("code", name="uq_tickets_code"),
        # Один билет на пару email + событие: повторная покупка возвращает существующий билет.
        UniqueConstraint("email", "event_id", name="uq_tickets_email_event"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUIDType(), ForeignKey("events.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), index=True)
    participants: Mapped[list[str]] = mapped_column(EncryptedJSON, default=list)
    code: Mapped[str] = mapped_column(String(32), index=True)
    qr_payload: Mapped[str] = mapped_column(Text)
    status: Mapped[TicketStatus] = mapped_column(Enum(TicketStatus), default=TicketStatus.prepared)
    checked_in_at: Mapped[datetime | None] = mapped_column()
    # Зафиксированная на момент покупки итоговая цена билета (руб., уже со скидкой).
    price: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ticket_type_id: Mapped[uuid.UUID | None] = mapped_column(
        UUIDType(), ForeignKey("ticket_types.id", ondelete="SET NULL"), nullable=True, index=True
    )
    ticket_type_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    promo_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    discount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Когда отправлено Telegram-напоминание за 24 часа (чтобы не дублировать).
    reminder_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    event: Mapped[Event] = relationship(back_populates="tickets")


class MagicLoginCode(Base):
    """Одноразовый код входа в «Мои билеты» (отправляется на email, хранится только хеш)."""

    __tablename__ = "magic_login_codes"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(255), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelegramLink(Base):
    """Связка email покупателя с Telegram-чатом (подключение через /start <code> в боте)."""

    __tablename__ = "telegram_links"

    id: Mapped[uuid.UUID] = uuid_pk()
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    link_code: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True, index=True)
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelegramMessage(Base):
    """Исходящие сообщения бота (outbox): пишутся всегда, отправляются при заданном токене бота."""

    __tablename__ = "telegram_messages"

    id: Mapped[uuid.UUID] = uuid_pk()
    chat_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), default="message")
    text: Mapped[str] = mapped_column(EncryptedText)
    sent: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(EncryptedText, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class IdempotencyKey(Base):
    """Ключ идемпотентности POST /api/tickets: повтор с тем же ключом возвращает тот же билет."""

    __tablename__ = "idempotency_keys"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(255))
    event_id: Mapped[uuid.UUID] = mapped_column(UUIDType())
    ticket_code: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Partner(Base, TimestampMixin):
    __tablename__ = "partners"

    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    logo_url: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Contact(Base, TimestampMixin):
    __tablename__ = "contacts"

    id: Mapped[uuid.UUID] = uuid_pk()
    type: Mapped[str] = mapped_column(String(80))
    value: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class SiteSettings(Base, TimestampMixin):
    """Singleton row (id=1) with the site theme."""

    __tablename__ = "site_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    bg: Mapped[str] = mapped_column(String(16), default="#080808")
    text: Mapped[str] = mapped_column(String(16), default="#f4f4f1")
    accent: Mapped[str | None] = mapped_column(String(16))
