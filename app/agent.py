"""AI-агент консьержа: инструменты (tools), LLM tool-calling, маршрутизатор на правилах и семантический кэш.

Агент отвечает на вопрос гостя за минимальное число токенов — три уровня по стоимости:

0. **Кэш** — нормализованный вопрос + отпечаток данных события (цены, остатки, промокоды, описание).
   Если данные события не менялись, ответ отдаётся из памяти: 0 токенов, ~0 мс.
1. **Правила** — детерминированный маршрутизатор (0 токенов) выбирает инструменты, ответ собирается
   из их данных. Используется, когда LLM не настроен, недоступен или исчерпал дневной бюджет.
2. **LLM tool-calling** — модель получает только сжатые результаты предвыбранных инструментов и короткий
   вопрос; при необходимости сама вызывает инструменты (function calling), максимум MAX_TOOL_ROUNDS раундов.

Все факты (цены, остатки, промокоды, место) модель получает только через инструменты — не «из головы»,
поэтому выдуманные цены невозможны по построению.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from collections import OrderedDict

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ai_usage
from app.config import settings
from app.llm import (
    MAX_ANSWER_CHARS,
    MAX_QUESTION_LEN,
    SYSTEM_PROMPT,
    chat_completion,
    rule_based_answer,
)
from app.models import Event, PromoCode
from app.offers import apply_promo, validate_promo

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 2  # LLM может вызвать инструменты не более чем в двух раундах
MAX_TOOL_CALLS_PER_ROUND = 3
CACHE_TTL_SECONDS = 600
CACHE_MAX_ENTRIES = 256
MAX_DESCRIPTION_IN_TOOL = 600  # описание в инструменте обрезается — экономия промпта

TOOL_NAMES = ("get_event_facts", "get_ticket_offers", "estimate_price", "get_delivery_options")

AGENT_SYSTEM_PROMPT = (
    SYSTEM_PROMPT
    + " Все факты — только из блока «Данные события» и результатов инструментов: если для ответа нужна цена "
    "со скидкой или остаток — вызови estimate_price / get_ticket_offers, а не придумывай значения. "
    "Если инструмент вернул error — передай его текст гостю."
)


# --------------------------------------------------------------------------- инструменты


def tool_definitions() -> list[dict]:
    """Описания инструментов в формате OpenAI function calling (компактные — меньше токенов в промпте)."""
    return [
        {
            "type": "function",
            "function": {
                "name": "get_event_facts",
                "description": "Факты события: описание, дата, место, адрес. Для вопросов о дресс-коде, парковке, еде, возрасте, входе.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_ticket_offers",
                "description": "Типы билетов с ценами и остатками, общий лимит мест.",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "estimate_price",
                "description": "Итоговая цена билета с учётом промокода.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ticket_type": {
                            "type": "string",
                            "description": "Название типа билета (например Early bird). Пусто, если тип один.",
                        },
                        "promo_code": {"type": "string", "description": "Промокод, если гость его назвал"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_delivery_options",
                "description": "Как получить билет: Telegram-бот, календарь .ics, «Мои билеты».",
                "parameters": {"type": "object", "properties": {}, "required": []},
            },
        },
    ]


def _active_types(event: Event) -> list:
    return sorted((t for t in event.ticket_types if t.is_active), key=lambda t: (t.sort_order, t.name))


def _event_facts(event: Event) -> dict:
    description = " ".join((event.description or "").split())
    if len(description) > MAX_DESCRIPTION_IN_TOOL:
        description = description[: MAX_DESCRIPTION_IN_TOOL - 1].rstrip() + "…"
    when = event.date_label
    if not when and event.date:
        when = event.date.strftime("%d.%m.%Y %H:%M")
    return {
        "title": event.title,
        "when": when,
        "place": event.place,
        "address": event.address,
        "description": description or None,
    }


def _ticket_offers(event: Event, db: Session | None) -> dict:
    types = _active_types(event)
    if types:
        tickets = [
            {"name": t.name, "price": t.price, "remaining": t.remaining} for t in types
        ]
    else:
        tickets = [{"name": "Стандартный", "price": event.price, "remaining": event.remaining}]
    promo_count = 0
    if db is not None:
        promo_count = len(
            db.scalars(
                select(PromoCode).where(PromoCode.event_id == event.id, PromoCode.is_active.is_(True))
            ).all()
        )
    return {"tickets": tickets, "capacity": event.capacity, "remaining": event.remaining, "active_promos": promo_count}


def _estimate_price(event: Event, db: Session | None, args: dict) -> dict:
    types = _active_types(event)
    ticket_type = None
    wanted = str(args.get("ticket_type") or "").strip().lower()
    if types:
        if wanted:
            ticket_type = next((t for t in types if wanted == t.name.lower() or wanted in t.name.lower()), None)
            if ticket_type is None:
                return {"error": "Тип билета не найден", "options": [t.name for t in types]}
        elif len(types) == 1:
            ticket_type = types[0]
        else:
            return {"error": "Уточните тип билета", "options": [t.name for t in types]}
    base_price = (ticket_type.price if ticket_type is not None else event.price) or 0

    code = str(args.get("promo_code") or "").strip().upper() or None
    promo = None
    if code and db is not None:
        promo = db.scalar(
            select(PromoCode).where(PromoCode.event_id == event.id, PromoCode.code == code)
        )
    try:
        validate_promo(promo, code)
    except HTTPException as exc:
        return {"error": exc.detail}
    discount, final_price = apply_promo(base_price, promo)
    return {
        "ticket_type": ticket_type.name if ticket_type is not None else "Стандартный",
        "base_price": base_price,
        "discount": discount,
        "final_price": final_price,
        "promo": (
            {"code": promo.code, "type": promo.discount_type, "value": promo.value} if promo is not None else None
        ),
    }


def _delivery_options(event: Event) -> dict:
    bot = None
    if settings.telegram_configured and settings.telegram_bot_username:
        bot = "@" + settings.telegram_bot_username.lstrip("@")
    return {"telegram_bot": bot, "calendar_ics": True, "my_tickets_page": "my.html"}


def run_tool(name: str, args: dict | None, event: Event, db: Session | None = None) -> dict:
    """Выполнить инструмент по данным события (детерминированно, без LLM)."""
    args = args or {}
    if name == "get_event_facts":
        return _event_facts(event)
    if name == "get_ticket_offers":
        return _ticket_offers(event, db)
    if name == "estimate_price":
        return _estimate_price(event, db, args)
    if name == "get_delivery_options":
        return _delivery_options(event)
    return {"error": f"Неизвестный инструмент {name}"}


# --------------------------------------------------------------------------- маршрутизатор (0 токенов)


_PROMO_RE = re.compile(r"\b(?=[A-ZА-ЯЁ0-9]{4,12}\b)(?=[^\s]*[A-ZА-ЯЁ])[A-ZА-ЯЁ0-9]{4,12}\b")

_RULE_ROUTES: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (
        ("telegram", "телеграм", "бот", "календар", "ics", "мои билеты", "my html", "потерял", "не пришло"),
        ("get_delivery_options",),
    ),
    (
        (
            "сколько",
            "цена",
            "стоит",
            "билет",
            "тариф",
            "early",
            "стандарт",
            "vip",
            "бесплат",
            "оплат",
            "скидк",
            "промокод",
            "дешев",
            "мест",
        ),
        ("get_ticket_offers",),
    ),
    (
        (
            "надеть",
            "одеть",
            "дресс",
            "одежд",
            "стиль",
            "парков",
            "машин",
            "авто",
            "еда",
            "напит",
            "бар",
            "алкогол",
            "меню",
            "возраст",
            "дети",
            "описан",
            "вход",
            "добраться",
            "метро",
            "где",
            "адрес",
            "когда",
            "дата",
            "время",
        ),
        ("get_event_facts",),
    ),
)


def normalize_question(question: str) -> str:
    lowered = question.lower().replace("ё", "е")
    lowered = re.sub(r"[^a-zа-я0-9\s]", " ", lowered)
    return " ".join(lowered.split())


def extract_promo_code(question: str) -> str | None:
    """Промокод в вопросе — «большое» слово латиницей/кириллицей: DATE10, MIDNIGHT20, AFTERGLOW."""
    for match in _PROMO_RE.findall(question):
        if any(ch.isalpha() for ch in match):
            return match
    return None


def route_tools(question: str) -> tuple[str, ...]:
    """Выбрать инструменты для предвыборки по ключевым словам вопроса (0 токенов)."""
    normalized = normalize_question(question)
    for keywords, tools in _RULE_ROUTES:
        if any(keyword in normalized for keyword in keywords):
            result = list(tools)
            if "get_ticket_offers" in result and extract_promo_code(question):
                result.append("estimate_price")
            return tuple(result)
    return ("get_event_facts", "get_ticket_offers")


# --------------------------------------------------------------------------- кэш


class AnswerCache:
    """LRU-кэш ответов LLM с TTL: ключ = нормализованный вопрос + отпечаток данных события."""

    def __init__(self, maxsize: int = CACHE_MAX_ENTRIES, ttl: int = CACHE_TTL_SECONDS) -> None:
        self._items: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()
        self.maxsize = maxsize
        self.ttl = ttl

    def get(self, key: str) -> dict | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            created, value = item
            if time.time() - created > self.ttl:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return dict(value)

    def set(self, key: str, value: dict) -> None:
        with self._lock:
            while len(self._items) >= self.maxsize:
                self._items.popitem(last=False)
            self._items[key] = (time.time(), dict(value))

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)


answer_cache = AnswerCache()


def _fingerprint(event: Event, db: Session | None) -> str:
    """Отпечаток данных, от которых зависит ответ: изменился — кэш больше не валиден."""
    parts = [
        event.title,
        event.date_label or "",
        event.place or "",
        event.address or "",
        str(event.capacity),
        str(event.remaining),
        "|".join(f"{t.name}:{t.price}:{t.remaining}" for t in _active_types(event)),
        hashlib.sha1((event.description or "").encode("utf-8")).hexdigest()[:10],
    ]
    if db is not None:
        promos = db.scalars(select(PromoCode).where(PromoCode.event_id == event.id)).all()
        parts.append("|".join(f"{p.code}:{p.used_count}:{int(bool(p.is_active))}" for p in promos))
    parts.append(str(settings.telegram_configured))
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def cache_key(event: Event, question: str, db: Session | None) -> str:
    return f"{event.id}:{normalize_question(question)}:{_fingerprint(event, db)}"


# --------------------------------------------------------------------------- LLM-цикл


def _compact_results(results: dict[str, dict]) -> str:
    return "\n".join(
        f"{name}: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}"
        for name, data in results.items()
    )


def build_agent_messages(event: Event, question: str, prefetched: dict[str, dict]) -> list[dict[str, str]]:
    """Промпт: короткая инструкция + сжатые данные инструментов + вопрос. Без истории чата."""
    facts = _compact_results(prefetched)
    return [
        {"role": "system", "content": AGENT_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"Данные события «{event.title}»:\n{facts}\n\nВопрос гостя: {question}",
        },
    ]


def _llm_answer(event: Event, question: str, db: Session | None, prefetched: dict[str, dict]) -> dict | None:
    """Tool-calling цикл: LLM → tool_calls → инструменты → LLM → ответ. None при ошибке/лимите раундов."""
    messages = build_agent_messages(event, question, prefetched)
    tools_used = list(prefetched.keys())
    prompt_tokens = completion_tokens = 0
    try:
        for _round in range(MAX_TOOL_ROUNDS + 1):
            response = chat_completion(messages, tools=tool_definitions())
            if response is None:
                return None
            message = response.get("message") or {}
            usage = response.get("usage") or {}
            prompt_tokens += int(usage.get("prompt_tokens") or 0)
            completion_tokens += int(usage.get("completion_tokens") or 0)
            calls = message.get("tool_calls") or []
            if not calls:
                content = str(message.get("content") or "").strip()
                if not content:
                    return None
                return {
                    "answer": content[:MAX_ANSWER_CHARS],
                    "tools": tools_used,
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                }
            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": calls,
                }
            )
            for call in calls[:MAX_TOOL_CALLS_PER_ROUND]:
                function = call.get("function") or {}
                name = function.get("name") or ""
                try:
                    arguments = json.loads(function.get("arguments") or "{}")
                except ValueError:
                    arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {}
                result = run_tool(name, arguments, event, db) if name in TOOL_NAMES else {"error": "unknown tool"}
                tools_used.append(name)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or "",
                        "content": json.dumps(result, ensure_ascii=False, separators=(",", ":")),
                    }
                )
        log.warning("LLM agent exceeded %s tool rounds, falling back to rules", MAX_TOOL_ROUNDS)
        return None
    except (TypeError, KeyError, AttributeError, ValueError) as exc:
        log.warning("LLM agent loop failed, using rules fallback: %s", exc)
        return None


# --------------------------------------------------------------------------- точка входа


def _finish(
    answer: str,
    source: str,
    *,
    tools: list[str],
    started: float,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    saved_tokens: int = 0,
    budget_fallback: bool = False,
) -> dict:
    latency_ms = int((time.perf_counter() - started) * 1000)
    ai_usage.record(
        source,
        model=model if source == "llm" else None,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        tools=len([t for t in tools if t in TOOL_NAMES]),
        saved_tokens=saved_tokens,
        latency_ms=latency_ms,
        budget_fallback=budget_fallback,
    )
    return {
        "answer": answer,
        "source": source,
        "model": model if source == "llm" else None,
        "tools": tools,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "tokens": prompt_tokens + completion_tokens,
        "cached": source == "cache",
        "budget_exceeded": budget_fallback,
        "latency_ms": latency_ms,
    }


def ask_agent(event: Event, question: str, db: Session | None = None) -> dict:
    """Ответ консьержа: кэш → LLM-агент → правила (каждый следующий уровень — при недоступности предыдущего)."""
    started = time.perf_counter()
    clean_question = " ".join(question.split())[:MAX_QUESTION_LEN]
    prefetched_names = list(route_tools(clean_question))
    prefetched = {name: run_tool(name, {}, event, db) for name in prefetched_names}

    if not settings.llm_configured:
        return _finish(rule_based_answer(event, clean_question), "rules", tools=prefetched_names, started=started)

    key = cache_key(event, clean_question, db)
    cached = answer_cache.get(key)
    if cached is not None:
        return _finish(
            cached["answer"],
            "cache",
            tools=list(cached.get("tools") or []),
            started=started,
            model=cached.get("model"),
            saved_tokens=ai_usage.avg_llm_tokens(),
        )

    if ai_usage.budget_remaining() == 0:
        return _finish(
            rule_based_answer(event, clean_question),
            "rules",
            tools=prefetched_names,
            started=started,
            saved_tokens=ai_usage.avg_llm_tokens(),
            budget_fallback=True,
        )

    llm_result = _llm_answer(event, clean_question, db, prefetched)
    if llm_result is None:
        return _finish(
            rule_based_answer(event, clean_question),
            "rules",
            tools=prefetched_names,
            started=started,
            saved_tokens=ai_usage.avg_llm_tokens(),
        )

    answer_cache.set(
        key,
        {"answer": llm_result["answer"], "tools": llm_result["tools"], "model": settings.llm_model},
    )
    return _finish(
        llm_result["answer"],
        "llm",
        tools=llm_result["tools"],
        started=started,
        model=settings.llm_model,
        prompt_tokens=llm_result["prompt_tokens"],
        completion_tokens=llm_result["completion_tokens"],
    )
