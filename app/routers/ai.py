"""AI-консьерж события: POST /api/ai/concierge (LLM или локальные правила)."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.llm import ask_concierge
from app.models import Event, EventKind
from app.rate_limit import rate_limit_ai
from app.schemas import ConciergeIn, ConciergeOut

router = APIRouter(prefix="/api/ai", tags=["ai-concierge"])
Db = Annotated[Session, Depends(get_db)]


@router.post("/concierge", response_model=ConciergeOut)
def concierge(
    payload: ConciergeIn,
    db: Db,
    _rate_limit: Annotated[None, Depends(rate_limit_ai)],
):
    """Ответить на вопрос гостя о событии.

    Если задан LLM (LLM_API_KEY / LLM_API_BASE / LLM_MODEL) — отвечает модель по сжатому контексту события;
    иначе (или при ошибке/таймауте LLM) — детерминированные локальные правила, без внешних запросов.
    """
    event = db.get(Event, uuid.UUID(str(payload.event_id)))
    if event is None or event.kind != EventKind.event or not event.published:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    result = ask_concierge(event, payload.question)
    return ConciergeOut(**result)
