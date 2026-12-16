"""Учёт использования AI-консьержа: запросы, источники ответа, токены и экономия от кэша.

In-memory счётчики одного процесса API (для демо и дашборда этого достаточно):
- `record()` вызывается после каждого ответа: сколько токенов потрачено, чем отвечено (llm / rules / cache);
- `snapshot()` отдаёт агрегаты для GET /api/admin/ai/usage и панели «AI-консьерж» в админке;
- `budget_remaining()` — дневной лимит токенов LLM (LLM_DAILY_TOKEN_BUDGET, 0 = без лимита): когда исчерпан,
  агент перестаёт ходить в LLM и отвечает правилами (0 токенов), чтобы демо не «сжигало» бюджет ключа.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict

from app.config import settings

_lock = threading.Lock()

_stats: dict = {
    "requests": 0,
    "llm": 0,
    "rules": 0,
    "cache_hits": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "tokens_saved": 0,  # токены, которые ушлись бы на LLM, если бы ответ не пришёл из кэша/правил
    "tool_calls": 0,
    "budget_fallbacks": 0,
    "latency_ms_total": 0,
    "started_at": time.time(),
}
_models: "OrderedDict[str, dict]" = OrderedDict()


def reset() -> None:
    with _lock:
        for key in _stats:
            if key == "started_at":
                _stats[key] = time.time()
            else:
                _stats[key] = 0
        _models.clear()


def record(
    source: str,
    *,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    tools: int = 0,
    saved_tokens: int = 0,
    latency_ms: int = 0,
    budget_fallback: bool = False,
) -> None:
    """Зафиксировать один ответ консьержа. source: "llm" | "rules" | "cache"."""
    with _lock:
        _stats["requests"] += 1
        _stats[source if source in ("llm", "rules", "cache") else "rules"] += 1
        _stats["prompt_tokens"] += max(0, prompt_tokens)
        _stats["completion_tokens"] += max(0, completion_tokens)
        _stats["tokens_saved"] += max(0, saved_tokens)
        _stats["tool_calls"] += max(0, tools)
        _stats["latency_ms_total"] += max(0, latency_ms)
        if budget_fallback:
            _stats["budget_fallbacks"] += 1
        if source == "llm" and model:
            entry = _models.setdefault(model, {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0})
            entry["requests"] += 1
            entry["prompt_tokens"] += max(0, prompt_tokens)
            entry["completion_tokens"] += max(0, completion_tokens)
            _models.move_to_end(model)


def total_tokens() -> int:
    with _lock:
        return _stats["prompt_tokens"] + _stats["completion_tokens"]


def budget_remaining() -> int | None:
    """Сколько токенов LLM осталось в дневном бюджете (None — бюджет не задан)."""
    budget = settings.llm_daily_token_budget
    if budget <= 0:
        return None
    return max(0, budget - total_tokens())


def avg_llm_tokens() -> int:
    """Средний размер LLM-ответа по истории — им оцениваем «сэкономленные» токены для кэша и правил."""
    with _lock:
        llm_requests = _stats["llm"]
        if not llm_requests:
            return 0
        return (_stats["prompt_tokens"] + _stats["completion_tokens"]) // llm_requests


def snapshot() -> dict:
    with _lock:
        data = dict(_stats)
        models = {name: dict(entry) for name, entry in _models.items()}
    requests = data["requests"]
    total = data["prompt_tokens"] + data["completion_tokens"]
    budget = settings.llm_daily_token_budget
    cost_usd = round(
        data["prompt_tokens"] / 1000 * settings.llm_price_per_1k_prompt_usd
        + data["completion_tokens"] / 1000 * settings.llm_price_per_1k_completion_usd,
        6,
    )
    return {
        "requests": requests,
        "llm_requests": data["llm"],
        "rules_requests": data["rules"],
        "cache_hits": data["cache_hits"],
        "cache_hit_rate": round(data["cache_hits"] / requests * 100, 1) if requests else 0.0,
        "prompt_tokens": data["prompt_tokens"],
        "completion_tokens": data["completion_tokens"],
        "total_tokens": total,
        "tokens_saved": data["tokens_saved"],
        "estimated_cost_usd": cost_usd,
        "tool_calls": data["tool_calls"],
        "budget_fallbacks": data["budget_fallbacks"],
        "avg_latency_ms": round(data["latency_ms_total"] / requests, 1) if requests else 0.0,
        "models": models,
        "llm_configured": settings.llm_configured,
        "llm_model": settings.llm_model if settings.llm_configured else None,
        "daily_token_budget": budget if budget > 0 else None,
        "budget_used_pct": round(total / budget * 100, 1) if budget > 0 else 0.0,
        "since": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(data["started_at"])),
    }
