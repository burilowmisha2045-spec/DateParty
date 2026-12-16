from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.integrations import generate_qr_png
from app.qr_store import delete_qr, save_qr
from app.models import (
    Admin,
    Contact,
    Event,
    EventKind,
    EventMedia,
    MediaKind,
    Partner,
    PromoCode,
    SiteSettings,
    Ticket,
    TicketStatus,
)
from app.schemas import (
    ContactOut,
    ContactWrite,
    ContactsBulkWrite,
    EventOut,
    EventWrite,
    MediaCreate,
    MediaOut,
    PartnerOut,
    PartnerWrite,
    RecapOut,
    RecapWrite,
    SettingsOut,
    SettingsWrite,
    TicketAdminOut,
    TicketCheckInOut,
    TicketVerifyOut,
)
from app.security import require_admin, require_owner, require_staff
from app.storage import save_upload
from app.ticket_tokens import sign_ticket_qr
from app.tickets import find_ticket

router = APIRouter(
    prefix="/api/admin",
    tags=["admin"],
    dependencies=[Depends(require_staff)],
)

Db = Annotated[Session, Depends(get_db)]
CurrentAdmin = Annotated[Admin, Depends(require_staff)]
# Только owner (и устаревшая роль admin): настройки, партнёры, контакты.
Owner = Annotated[Admin, Depends(require_owner)]


def _event_or_404(db: Session, event_id: uuid.UUID) -> Event:
    event = db.get(Event, event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return event


def _apply_event_fields(event: Event, payload: EventWrite) -> None:
    values = payload.model_dump(exclude_unset=True)
    if values.get("price") is None:
        values.pop("price", None)  # цена не может быть NULL: пустое поле = не менять
    if "kind" in values:
        try:
            values["kind"] = EventKind(values["kind"])
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid event kind")
    for key, value in values.items():
        setattr(event, key, value)


# ---------- Events ----------

@router.get("/events", response_model=list[EventOut])
def admin_list_events(db: Db, include_recaps: Annotated[bool, Query()] = False):
    stmt = select(Event)
    if not include_recaps:
        stmt = stmt.where(Event.kind == EventKind.event)
    stmt = stmt.order_by(Event.created_at.desc())
    return list(db.scalars(stmt).all())


@router.post("/events", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def admin_create_event(payload: EventWrite, db: Db, admin: CurrentAdmin):
    if not payload.title:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="title is required")
    event = Event(published=True)
    _apply_event_fields(event, payload)
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


@router.get("/events/{event_id}", response_model=EventOut)
def admin_get_event(event_id: uuid.UUID, db: Db, admin: CurrentAdmin):
    return _event_or_404(db, event_id)


@router.put("/events/{event_id}", response_model=EventOut)
def admin_update_event(event_id: uuid.UUID, payload: EventWrite, db: Db, admin: CurrentAdmin):
    event = _event_or_404(db, event_id)
    _apply_event_fields(event, payload)
    db.commit()
    db.refresh(event)
    return event


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_event(event_id: uuid.UUID, db: Db, admin: CurrentAdmin):
    event = _event_or_404(db, event_id)
    tickets = list(event.tickets)
    codes = [ticket.code for ticket in tickets]
    for ticket in tickets:
        db.delete(ticket)
    for promo in db.scalars(select(PromoCode).where(PromoCode.event_id == event.id)).all():
        db.delete(promo)
    db.flush()
    db.delete(event)
    db.commit()
    for code in codes:
        delete_qr(code)


# ---------- Media / uploads ----------

@router.post("/media", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
async def admin_upload_media(
    file: Annotated[UploadFile, File()],
    kind: Annotated[str, Form()] = "photo",
    event_id: Annotated[uuid.UUID | None, Form()] = None,
    caption: Annotated[str | None, Form()] = None,
    db: Session = Depends(get_db),
    admin: Admin = Depends(require_admin),
):
    try:
        media_kind = MediaKind(kind)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media kind")

    if event_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="event_id is required")
    if db.get(Event, event_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")

    url = await save_upload(file)
    media = EventMedia(event_id=event_id, kind=media_kind, url=url, caption=caption)
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


@router.post("/media/url", response_model=MediaOut, status_code=status.HTTP_201_CREATED)
def admin_add_media_url(payload: MediaCreate, db: Db, admin: CurrentAdmin):
    if payload.event_id is None or db.get(Event, payload.event_id) is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="event_id is required")
    try:
        kind = MediaKind(payload.kind)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid media kind")
    media = EventMedia(
        event_id=payload.event_id,
        kind=kind,
        url=payload.url,
        caption=payload.caption,
        sort_order=payload.sort_order,
    )
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


# ---------- Partners ----------

@router.post("/partners", response_model=PartnerOut, status_code=status.HTTP_201_CREATED)
def admin_create_partner(payload: PartnerWrite, db: Db, admin: Owner):
    if not payload.name:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="name is required")
    partner = Partner()
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(partner, key, value)
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return partner


@router.put("/partners/{partner_id}", response_model=PartnerOut)
def admin_update_partner(partner_id: uuid.UUID, payload: PartnerWrite, db: Db, admin: Owner):
    partner = db.get(Partner, partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(partner, key, value)
    db.commit()
    db.refresh(partner)
    return partner


@router.delete("/partners/{partner_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_partner(partner_id: uuid.UUID, db: Db, admin: Owner):
    partner = db.get(Partner, partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Partner not found")
    db.delete(partner)
    db.commit()


# ---------- Contacts ----------

@router.post("/contacts", response_model=ContactOut, status_code=status.HTTP_201_CREATED)
def admin_create_contact(payload: ContactWrite, db: Db, admin: Owner):
    missing = [field for field in ("type", "value") if not getattr(payload, field)]
    if missing:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Missing: {', '.join(missing)}")
    contact = Contact()
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(contact, key, value)
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


@router.put("/contacts", response_model=list[ContactOut])
def admin_replace_contacts(payload: ContactsBulkWrite, db: Db, admin: Owner):
    """Full replacement of the contacts list (matches PUT /api/admin/contacts)."""
    db.query(Contact).delete()
    for index, raw in enumerate(payload.contacts):
        db.add(
            Contact(
                type=raw.type or "Contact",
                value=raw.value or "",
                url=raw.url,
                sort_order=raw.sort_order if raw.sort_order is not None else index,
                is_active=raw.is_active if raw.is_active is not None else True,
            )
        )
    db.commit()
    return list(db.scalars(select(Contact).order_by(Contact.sort_order)).all())


@router.put("/contacts/{contact_id}", response_model=ContactOut)
def admin_update_contact(contact_id: uuid.UUID, payload: ContactWrite, db: Db, admin: Owner):
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(contact, key, value)
    db.commit()
    db.refresh(contact)
    return contact


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_contact(contact_id: uuid.UUID, db: Db, admin: Owner):
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found")
    db.delete(contact)
    db.commit()


# ---------- Recaps (event_media.kind = 'recap') ----------

def _recap_or_404(db: Session, recap_id: uuid.UUID) -> tuple[Event, EventMedia]:
    media = db.get(EventMedia, recap_id)
    if media is None or media.kind != MediaKind.recap:
        event = db.get(Event, recap_id)
        media = db.scalar(
            select(EventMedia).where(
                EventMedia.event_id == recap_id, EventMedia.kind == MediaKind.recap
            )
        )
        if event is None or media is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recap not found")
        return event, media
    event = db.get(Event, media.event_id)
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Recap not found")
    return event, media


def _recap_out(event: Event, media: EventMedia) -> RecapOut:
    from app.schemas import MediaOut

    all_media = [
        MediaOut.model_validate(m)
        for m in event.media
    ]
    return RecapOut(
        id=media.id,
        title=event.title,
        date=media.caption or event.date_label,
        image=media.url,
        event_id=event.id,
        media_id=media.id,
        media=all_media,
    )


@router.post("/recaps", response_model=RecapOut, status_code=status.HTTP_201_CREATED)
def admin_create_recap(payload: RecapWrite, db: Db, admin: CurrentAdmin):
    if payload.event_id:
        event = _event_or_404(db, payload.event_id)
    else:
        event = Event(
            title=payload.title,
            date_label=payload.date,
            image=payload.image,
            kind=EventKind.recap,
            published=True,
        )
        db.add(event)
        db.flush()
    media = EventMedia(
        event_id=event.id, kind=MediaKind.recap, url=payload.image, caption=payload.date, sort_order=0
    )
    db.add(media)
    if payload.video_url:
        db.add(
            EventMedia(
                event_id=event.id,
                kind=MediaKind.video,
                url=payload.video_url,
                caption=payload.date,
                sort_order=1,
            )
        )
    db.commit()
    db.refresh(media)
    return _recap_out(event, media)


@router.put("/recaps/{recap_id}", response_model=RecapOut)
def admin_update_recap(recap_id: uuid.UUID, payload: RecapWrite, db: Db, admin: CurrentAdmin):
    event, media = _recap_or_404(db, recap_id)
    event.title = payload.title
    event.date_label = payload.date
    event.image = payload.image
    media.url = payload.image
    media.caption = payload.date
    if payload.video_url:
        video = db.scalar(
            select(EventMedia).where(
                EventMedia.event_id == event.id, EventMedia.kind == MediaKind.video
            )
        )
        if video is None:
            db.add(
                EventMedia(
                    event_id=event.id,
                    kind=MediaKind.video,
                    url=payload.video_url,
                    caption=payload.date,
                    sort_order=1,
                )
            )
        else:
            video.url = payload.video_url
    db.commit()
    db.refresh(media)
    return _recap_out(event, media)


@router.delete("/recaps/{recap_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_recap(recap_id: uuid.UUID, db: Db, admin: CurrentAdmin):
    event, media = _recap_or_404(db, recap_id)
    if event.kind == EventKind.recap:
        db.delete(event)  # cascade removes its recap media
    else:
        db.delete(media)  # keep the event and its other media
    db.commit()


# ---------- Settings ----------

@router.get("/settings", response_model=SettingsOut)
def admin_get_settings(db: Db, admin: Owner):
    row = db.get(SiteSettings, 1)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settings not initialized")
    return row


@router.put("/settings", response_model=SettingsOut)
def admin_update_settings(payload: SettingsWrite, db: Db, admin: Owner):
    row = db.get(SiteSettings, 1)
    if row is None:
        row = SiteSettings(id=1)
        db.add(row)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return row


# ---------- Tickets: list / check-in / cancel / reinstate ----------

def _ticket_or_404(db: Session, code: str) -> Ticket:
    ticket = find_ticket(db, code)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket


def _ticket_admin_out(ticket: Ticket) -> TicketAdminOut:
    return TicketAdminOut.model_validate(ticket).model_copy(
        update={
            "qr_payload": sign_ticket_qr(ticket.qr_payload),
            "event_title": ticket.event.title,
        }
    )


@router.get("/tickets", response_model=list[TicketAdminOut])
def admin_list_tickets(
    db: Db,
    admin: CurrentAdmin,
    event_id: uuid.UUID | None = None,
    status: str | None = None,
    q: str | None = None,
):
    stmt = select(Ticket).order_by(Ticket.created_at.desc())
    if event_id is not None:
        stmt = stmt.where(Ticket.event_id == event_id)
    if status:
        try:
            stmt = stmt.where(Ticket.status == TicketStatus(status))
        except ValueError:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid ticket status")
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Ticket.email.ilike(like), Ticket.code.ilike(like)))
    return [_ticket_admin_out(t) for t in db.scalars(stmt).all()]


@router.get("/tickets/verify", response_model=TicketVerifyOut)
def admin_verify_ticket(code: str, db: Db, admin: CurrentAdmin):
    """Проверка билета сотрудником: принимает короткий код или подписанный QR-токен."""
    ticket = find_ticket(db, code)
    if ticket is None:
        return TicketVerifyOut(found=False)
    return TicketVerifyOut(
        found=True,
        code=ticket.code,
        status=ticket.status.value,
        event_id=ticket.event_id,
        event_title=ticket.event.title,
        participants=ticket.participants,
        checked_in_at=ticket.checked_in_at,
    )


@router.post("/tickets/{code}/check-in", response_model=TicketCheckInOut)
def admin_check_in(code: str, db: Db, admin: CurrentAdmin):
    ticket = _ticket_or_404(db, code)
    if ticket.status == TicketStatus.cancelled:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Билет отменён")
    if ticket.status == TicketStatus.checked_in:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Билет уже отмечен на входе")
    now = datetime.now(timezone.utc)
    # Одноразовый вход: атомарный переход issued -> checked_in.
    # При одновременных сканах одного QR обновление пройдёт только у одного запроса.
    result = db.execute(
        update(Ticket)
        .where(
            Ticket.id == ticket.id,
            Ticket.status.in_([TicketStatus.issued, TicketStatus.prepared]),
        )
        .values(status=TicketStatus.checked_in, checked_in_at=now)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Билет уже отмечен на входе")
    db.commit()
    db.refresh(ticket)
    # QR одноразовый: после входа удаляем его из папки активных QR.
    delete_qr(ticket.code)
    return TicketCheckInOut(
        code=ticket.code,
        status=ticket.status.value,
        checked_in_at=ticket.checked_in_at,
        event_id=ticket.event_id,
        event_title=ticket.event.title,
        participants=ticket.participants,
    )


@router.post("/tickets/{code}/cancel", response_model=TicketAdminOut)
def admin_cancel_ticket(code: str, db: Db, admin: CurrentAdmin):
    ticket = _ticket_or_404(db, code)
    if ticket.status == TicketStatus.checked_in:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Нельзя отменить билет с отметкой о входе"
        )
    ticket.status = TicketStatus.cancelled
    db.commit()
    db.refresh(ticket)
    delete_qr(ticket.code)
    return _ticket_admin_out(ticket)


@router.post("/tickets/{code}/reinstate", response_model=TicketAdminOut)
def admin_reinstate_ticket(code: str, db: Db, admin: CurrentAdmin):
    ticket = _ticket_or_404(db, code)
    if ticket.status != TicketStatus.cancelled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Восстанавливать можно только отменённые билеты"
        )
    ticket.status = TicketStatus.issued
    db.commit()
    db.refresh(ticket)
    # Возвращаем QR в папку активных кодов, чтобы восстановленным билетом снова можно было пройти.
    save_qr(ticket.code, generate_qr_png(sign_ticket_qr(ticket.qr_payload), ticket.event.accent))
    return _ticket_admin_out(ticket)
