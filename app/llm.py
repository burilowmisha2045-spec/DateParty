"""AI-консьерж события: компактный LLM-вызов (OpenAI-совместимый API) + детерминированный fallback.

Оптимизация токенов:
- в промпт попадает только сжатый контекст одного события (до 700 символов описания), без истории чата;
- жёсткий лимит ответа LLM_MAX_TOKENS (по умолчанию 220) и температуры;
- если LLM не настроен или недоступен — отвечают локальные правила по данным события (0 токенов).
"""
from __future__ import annotations

import collections
import json
import logging
import re
import urllib.error
import urllib.request

from app.config import settings
from app.models import Event, TicketStatus

log = logging.getLogger(__name__)

MAX_QUESTION_LEN = 400
MAX_DESCRIPTION_CHARS = 700
MAX_ANSWER_CHARS = 1200

SYSTEM_PROMPT = (
    "Ты — AI-консьерж событий Date Party. Отвечай по-русски, дружелюбно и кратко (1–3 предложения). "
    "Используй только факты из контекста события ниже. Если данных нет — честно скажи об этом "
    "и предложи уточнить у организатора. Не придумывай цены, время, скидки, промокоды и правила."
)


def _fmt_price(price: int | None) -> str:
    if not price:
        return "бесплатно"
    return f"{price} ₽"


def _active_types(event: Event) -> list:
    return [t for t in event.ticket_types if t.is_active]


def _sold_by_type(event: Event) -> dict:
    return collections.Counter(
        t.ticket_type_id for t in event.tickets if t.status != TicketStatus.cancelled
    )


def _types_summary(event: Event) -> str:
    types = _active_types(event)
    if not types:
        return _fmt_price(event.price)
    sold = _sold_by_type(event)
    parts: list[str] = []
    for t in types:
        part = f"{t.name} — {_fmt_price(t.price)}"
        if t.quantity is not None:
            part += f" (осталось {max(t.quantity - sold.get(t.id, 0), 0)})"
        parts.append(part)
    return "; ".join(parts)


def build_event_context(event: Event) -> str:
    """Сжатый факт-контекст события для промпта и fallback-ответов."""
    lines = [f"Событие: {event.title}"]
    if event.date_label:
        lines.append(f"Когда: {event.date_label}")
    elif event.date:
        lines.append(f"Когда: {event.date.strftime('%d.%m.%Y %H:%M')}")
    if event.place:
        lines.append(f"Место: {event.place}")
    if event.address:
        lines.append(f"Адрес: {event.address}")
    types = _active_types(event)
    if types:
        lines.append(f"Билеты: {_types_summary(event)}")
    else:
        lines.append(f"Цена билета: {_fmt_price(event.price)}")
    if event.capacity is not None:
        lines.append(f"Лимит мест: {event.capacity}, свободно: {event.remaining}")
    if event.description:
        desc = " ".join(event.description.split())
        if len(desc) > MAX_DESCRIPTION_CHARS:
            desc = desc[: MAX_DESCRIPTION_CHARS - 3].rstrip() + "..."
        lines.append(f"Описание: {desc}")
    return "\n".join(lines)


def build_messages(context: str, question: str) -> list[dict[str, str]]:
    """Компактный запрос: system-инструкция + один user-блок (контекст + вопрос). Без истории — экономим токены."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Контекст события:\n{context}\n\nВопрос гостя: {question}"},
    ]


def _sentences(text: str | None) -> list[str]:
    if not text:
        return []
    clean = " ".join(text.split())
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]


def _sentence_with(text: str | None, keywords: tuple[str, ...]) -> str | None:
    for sentence in _sentences(text):
        low = sentence.lower().replace("ё", "е")
        if any(keyword in low for keyword in keywords):
            return sentence[:260]
    return None


def rule_based_answer(event: Event, question: str) -> str:
    """Детерминированный ответ без LLM: быстрый, бесплатный и всегда на фактах события."""
    q = question.lower().replace("ё", "е")
    desc = event.description or ""
    when_bits = [b for b in (event.date_label, event.date.strftime("%d.%m.%Y %H:%M") if event.date else None) if b]
    when = when_bits[0] if when_bits else "дата уточняется"
    place_bits = [b for b in (event.place, event.address) if b]
    place = ", ".join(place_bits) if place_bits else "место уточняется"

    # 1) Telegram / календарь / как получить билет
    if any(k in q for k in ("telegram", "телеграм", "бот", "календар", "ics", ".ics")):
        if settings.telegram_bot_username:
            bot = f"@{settings.telegram_bot_username.lstrip('@')}"
            return (
                f"Билет приходит на email и хранится в разделе «Мои билеты» (my.html). Там же есть кнопка "
                f"«Добавить в календарь» (.ics) и «Получить билет в Telegram»: откройте {bot}, нажмите Start — "
                f"бот пришлёт билет с QR-кодом."
            )
        return (
            "Билет приходит на email и хранится в разделе «Мои билеты» (my.html): там есть кнопка "
            "«Добавить в календарь» (.ics) и привязка Telegram (когда бот настроен)."
        )

    # 2) Отмена / возврат / восстановление билета
    if any(k in q for k in ("возврат", "вернуть", "отмен", "отмен", "потерял", "не пришел", "не пришло")):
        return (
            "Отмена и возврат билета оформляются через организатора — после отмены QR перестаёт действовать. "
            "Если письмо с билетом не пришло, откройте my.html и запросите код входа на свой email."
        )

    # 3) Дресс-код / что надеть
    if any(k in q for k in ("надеть", "одеть", "дресс", "одежд", "стиль", "look", "что на мне")):
        found = _sentence_with(desc, ("дресс", "одежд", "стиль", "надеть", "формат"))
        if found:
            return f"Из описания события: {found}"
        return "Строгого дресс-кода в описании нет — приходите в удобной одежде и настроении Date Party."

    # 4) Парковка
    if any(k in q for k in ("парков", "parking", "машин", "авто")):
        found = _sentence_with(desc, ("парков", "машин", "авто"))
        if found:
            return f"Из описания события: {found}"
        return f"Информации о парковке в описании нет — уточните у организатора. Адрес: {event.address or event.place or 'уточняется'}."

    # 5) Где / как добраться
    if any(k in q for k in ("где", "адрес", "добраться", "вход", "локац", "место", "карт", "проезд", "метро", "этаж")):
        found = _sentence_with(desc, ("вход", "этаж", "метро", "добраться", "проход"))
        extra = f" {found}" if found else ""
        return f"Место: {place}.{extra} Точка отмечена на карте — на странице события есть ссылка «Открыть на карте»."

    # 6) Когда / дата / время
    if any(k in q for k in ("когда", "дата", "время", "во сколько", "начало", "до скольки", "старт")):
        return f"Событие «{event.title}» проходит: {when}. Место: {place}."

    # 7) Цена / билеты / промокод
    if any(k in q for k in ("сколько", "цена", "стоит", "билет", "тариф", "early", "стандарт", "vip", "бесплат", "оплат", "скидк", "промокод", "дешев")):
        parts: list[str] = []
        types = _active_types(event)
        sold = _sold_by_type(event)
        if types:
            items = []
            for t in types:
                item = f"{t.name} — {_fmt_price(t.price)}"
                if t.quantity is not None:
                    item += f" (осталось {max(t.quantity - sold.get(t.id, 0), 0)})"
                items.append(item)
            parts.append("Билеты: " + "; ".join(items) + ".")
        else:
            parts.append(f"Цена билета: {_fmt_price(event.price)}.")
        if event.capacity is not None:
            parts.append(f"Всего мест: {event.capacity}, свободно: {event.remaining}.")
        if "промокод" in q or "скидк" in q:
            parts.append("Промокод вводится в форме покупки билета — скидка пересчитается сразу.")
        return " ".join(parts)

    # 8) Еда / напитки
    if any(k in q for k in ("еда", "поесть", "напит", "бар", "алкогол", "меню", "кухн", "фуршет")):
        found = _sentence_with(desc, ("еда", "напит", "бар", "алкогол", "меню", "кухн", "фуршет", "депозит"))
        if found:
            return f"Из описания события: {found}"
        return "Информации о еде и напитках в описании нет — уточните у организатора."

    # 9) Возраст
    if any(k in q for k in ("18", "возраст", "дети", "подрост", "сколько лет")):
        found = _sentence_with(desc, ("18", "возраст", "лет"))
        if found:
            return f"Из описания события: {found}"
        return "Возрастные ограничения не указаны в описании — уточните у организатора."

    # 10) Общий обзор
    overview = [f"«{event.title}» — {when}. Место: {place}."]
    types = _active_types(event)
    if types:
        overview.append(f"Билеты: {_types_summary(event)}.")
    else:
        overview.append(f"Цена билета: {_fmt_price(event.price)}.")
    if event.capacity is not None:
        overview.append(f"Свободно мест: {event.remaining}.")
    overview.append("Спросите, что надеть, как добраться, какие есть билеты или как получить билет в Telegram.")
    return " ".join(overview)


def _chat(messages: list[dict[str, str]]) -> str | None:
    """Один запрос к OpenAI-совместимому /chat/completions. При любой ошибке возвращает None (→ fallback)."""
    url = settings.llm_api_base.rstrip("/") + "/chat/completions"
    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "max_tokens": settings.llm_max_tokens,
        "temperature": settings.llm_temperature,
    }
    headers = {"Content-Type": "application/json"}
    if settings.llm_api_key:
        headers["Authorization"] = f"Bearer {settings.llm_api_key}"
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
    )
    try:
        if settings.llm_proxy_url:
            proxy = settings.llm_proxy_url
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
            open_ctx = opener.open
        else:
            open_ctx = urllib.request.urlopen
        with open_ctx(request, timeout=settings.llm_timeout_seconds) as response:
            data = json.loads(response.read().decode("utf-8", errors="replace"))
        content = data["choices"][0]["message"]["content"]
        if isinstance(content, str) and content.strip():
            return content.strip()[:MAX_ANSWER_CHARS]
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        log.warning("LLM request failed, using rules fallback: %s", exc)
        return None


def ask_concierge(event: Event, question: str) -> dict:
    """Ответ AI-консьержа: LLM, если настроен и ответил; иначе локальные правила."""
    clean_question = " ".join(question.split())[:MAX_QUESTION_LEN]
    context = build_event_context(event)
    if settings.llm_configured:
        answer = _chat(build_messages(context, clean_question))
        if answer:
            return {"answer": answer, "source": "llm", "model": settings.llm_model}
    return {"answer": rule_based_answer(event, clean_question), "source": "rules", "model": None}
