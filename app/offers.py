"""Типы билетов, лимит мест и промокоды: расчёт цены и проверка доступности."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Event, PromoCode, TicketType


@dataclass
class PriceQuote:
    base_price: int
    discount: int
    final_price: int
    ticket_type: TicketType | None
    promo: PromoCode | None


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_promo_expired(promo: PromoCode, now: datetime | None = None) -> bool:
    valid_until = _as_utc(promo.valid_until)
    if valid_until is None:
        return False
    return (_as_utc(now) or datetime.now(timezone.utc)) > valid_until


def resolve_ticket_type(event: Event, ticket_type_id: uuid.UUID | None) -> TicketType | None:
    """Выбрать тип билета. Для событий с активными типами тип обязателен; иначе — legacy цена события."""
    active_types = [t for t in event.ticket_types if t.is_active]
    if ticket_type_id is not None:
        ticket_type = next((t for t in event.ticket_types if t.id == ticket_type_id), None)
        if ticket_type is None or not ticket_type.is_active:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Тип билета недоступен")
        return ticket_type
    if active_types:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Выберите тип билета")
    return None


def ensure_available(event: Event, ticket_type: TicketType | None) -> None:
    """Проверить остаток мест на событии и лимит выбранного типа билета (409 при нехватке)."""
    if event.capacity is not None and event.sold >= event.capacity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Места на это событие закончились",
        )
    if ticket_type is not None and ticket_type.quantity is not None and ticket_type.sold >= ticket_type.quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Билеты этого типа закончились",
        )


def find_promo(db: Session, event_id: uuid.UUID, code: str | None) -> PromoCode | None:
    if not code:
        return None
    return db.scalar(
        select(PromoCode).where(PromoCode.event_id == event_id, PromoCode.code == code.strip().upper())
    )


def apply_promo(base_price: int, promo: PromoCode | None) -> tuple[int, int]:
    """Вернуть (скидка, итоговая цена) для базовой цены и промокода."""
    if promo is None:
        return 0, base_price
    if promo.discount_type == "percent":
        discount = base_price * promo.value // 100
    else:
        discount = promo.value
    discount = max(0, min(base_price, discount))
    return discount, base_price - discount


def validate_promo(promo: PromoCode | None, code: str | None, now: datetime | None = None) -> None:
    """Проверить промокод, бросив 400 с понятным сообщением, если он не применим."""
    if not code:
        return
    if promo is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Промокод не найден")
    if not promo.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Промокод неактивен")
    if is_promo_expired(promo, now):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Срок действия промокода истёк")
    if promo.max_uses is not None and promo.used_count >= promo.max_uses:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Лимит использований промокода исчерпан"
        )


def quote_price(
    db: Session,
    event: Event,
    ticket_type_id: uuid.UUID | None,
    promo_code: str | None,
    *,
    now: datetime | None = None,
) -> PriceQuote:
    ticket_type = resolve_ticket_type(event, ticket_type_id)
    base_price = (ticket_type.price if ticket_type is not None else event.price) or 0
    code = promo_code.strip().upper() if promo_code else None
    promo = find_promo(db, event.id, code)
    validate_promo(promo, code, now)
    discount, final_price = apply_promo(base_price, promo)
    return PriceQuote(
        base_price=base_price,
        discount=discount,
        final_price=final_price,
        ticket_type=ticket_type,
        promo=promo,
    )
