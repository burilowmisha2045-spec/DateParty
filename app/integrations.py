from __future__ import annotations

import base64
import io
import logging
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Iterable
from uuid import UUID, uuid4

import grpc
import qrcode

from app import ticket_pb2, ticket_pb2_grpc
from app.config import settings

log = logging.getLogger("dateparty.integrations")


def _qr_color(color: str | None) -> str:
    """Цвет модулей QR (branded QR в цвете события). Некорректный цвет → чёрный."""
    if not color:
        return "#000000"
    color = color.strip()
    if color.startswith("#") and len(color) in (4, 7) and all(c in "#0123456789abcdefABCDEF" for c in color):
        return color
    return "#000000"


def _render_qr_png(payload: str, color: str | None = None) -> bytes:
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color=_qr_color(color), back_color="#ffffff")
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


def generate_qr_data_url(payload: str, color: str | None = None) -> str | None:
    """Render QR locally as a PNG data URL (в цвете события, если передан color)."""
    try:
        png = _render_qr_png(payload, color)
        return "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    except Exception:
        log.exception("Failed to render QR code locally")
        return None


def generate_qr_png(payload: str, color: str | None = None) -> bytes | None:
    """Render QR as PNG bytes (для письма, папки QR_DIR и Telegram)."""
    try:
        return _render_qr_png(payload, color)
    except Exception:
        log.exception("Failed to render QR code for email")
        return None


def issue_ticket_via_grpc(
    *, event_id: str, event_title: str, participants: Iterable[str], email: str
) -> UUID:
    """Call the existing gRPC ticket service and return the UUID from its response."""
    with grpc.insecure_channel(settings.grpc_target) as channel:
        stub = ticket_pb2_grpc.TicketServiceStub(channel)
        response = stub.IssueTicket(
            ticket_pb2.IssueTicketRequest(
                event_id=event_id,
                event_title=event_title,
                participants=list(participants),
                email=email,
            ),
            timeout=settings.grpc_timeout_seconds,
        )
    if not response.uuid:
        raise RuntimeError("gRPC ticket service returned empty uuid")
    return UUID(response.uuid)


def resolve_ticket_uuid(
    *, event_id: str, event_title: str, participants: Iterable[str], email: str
) -> UUID:
    """Use gRPC when reachable; fall back only when explicitly allowed."""
    try:
        return issue_ticket_via_grpc(
            event_id=event_id, event_title=event_title, participants=participants, email=email
        )
    except Exception:
        if settings.ticket_service_required:
            log.exception("Ticket service unavailable and TICKET_SERVICE_REQUIRED=true")
            raise
        log.warning(
            "Ticket gRPC service %s unavailable; using local UUID fallback",
            settings.grpc_target,
            exc_info=True,
        )
        return uuid4()


def notify_qr_generator(payload: dict) -> None:
    """Optional external QR Generator integration point."""
    if not settings.qr_service_url:
        return
    log.info("QR generator notification to %s: %s", settings.qr_service_url, payload)
    # Real implementation: HTTP/gRPC call to the external QR Generator.


def _deliver_email(message: EmailMessage, filename: str) -> None:
    """Отправить письмо по SMTP или (в dev-режиме) сохранить .eml в EMAIL_OUT_DIR."""
    if settings.smtp_host:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
            if settings.smtp_use_tls:
                # Проверяем сертификат и hostname: без этого STARTTLS уязвим к MITM.
                smtp.starttls(context=ssl.create_default_context())
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
        return

    # Local development fallback: keep a real .eml file instead of only logging.
    out_dir = Path(settings.email_out_dir)
    if not out_dir.is_absolute():
        out_dir = Path(__file__).resolve().parent.parent / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / filename
    path.write_bytes(message.as_bytes())
    log.info("Email saved to %s (SMTP not configured)", path)


def send_text_email(email: str, subject: str, body: str) -> None:
    """Простое текстовое письмо (например, код входа в «Мои билеты»)."""
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from
    message["To"] = email
    message.set_content(body)
    try:
        _deliver_email(message, f"magic-{uuid4().hex[:12]}.eml")
    except Exception:
        log.exception("Failed to send text email to %s", email)


def send_ticket_email(email: str, payload: dict) -> None:
    """Send the ticket QR to the buyer via SMTP, or save an .eml in dev mode."""
    message = EmailMessage()
    message["Subject"] = f"Ваш билет: {payload['event']}"
    message["From"] = settings.smtp_from
    message["To"] = email
    lines = [
        "Здравствуйте!",
        "",
        f"Ваш билет на «{payload['event']}».",
        f"Код билета: {payload['code']}",
        f"Участники: {', '.join(payload['participants']) or '—'}",
    ]
    if payload.get("ticket_type"):
        lines.append(f"Тип билета: {payload['ticket_type']}")
    if payload.get("price") is not None:
        lines.append(f"Цена: {payload['price']} ₽")
    if payload.get("promo_code"):
        lines.append(f"Промокод {payload['promo_code']}: скидка {payload.get('discount', 0)} ₽")
    lines += [
        "Покажите QR-код или код билета на входе.",
        "",
        f"UUID билета: {payload['uuid']}",
        "",
    ]
    message.set_content("\n".join(lines))
    png = payload.get("qr_png")
    if png:
        message.add_attachment(png, maintype="image", subtype="png", filename="ticket-qr.png")

    try:
        _deliver_email(message, f"{payload['code']}.eml")
    except Exception:
        log.exception("Failed to send ticket email to %s", email)
