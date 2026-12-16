"""In-memory rate limiter (скользящее окно) без внешних зависимостей.

Используется как FastAPI-зависимость на POST /api/tickets.
Лимит задаётся настройками RATE_LIMIT_TICKETS_MAX и RATE_LIMIT_TICKETS_WINDOW_SECONDS
(0 в MAX отключает ограничение).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.config import settings


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: float) -> tuple[bool, int]:
        """Зарегистрировать запрос. Возвращает (разрешён, через сколько секунд повторить)."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - window_seconds:
                hits.popleft()
            if len(hits) >= limit:
                retry_after = max(1, int(hits[0] + window_seconds - now) + 1)
                return False, retry_after
            hits.append(now)
            # Периодически вычищаем пустые ключи, чтобы память не росла бесконечно.
            if len(self._hits) > 10_000:
                for stale in [k for k, v in self._hits.items() if not v]:
                    self._hits.pop(stale, None)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


ticket_limiter = SlidingWindowLimiter()
magic_limiter = SlidingWindowLimiter()
ai_limiter = SlidingWindowLimiter()
login_limiter = SlidingWindowLimiter()
magic_verify_limiter = SlidingWindowLimiter()
verify_limiter = SlidingWindowLimiter()


def _client_key(request: Request) -> str:
    if settings.rate_limit_trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _enforce(
    limiter: SlidingWindowLimiter,
    key: str,
    limit: int,
    window_seconds: int,
    detail: str,
) -> None:
    if limit <= 0 or window_seconds <= 0:
        return
    allowed, retry_after = limiter.check(key, limit, window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=detail,
            headers={"Retry-After": str(retry_after)},
        )


def enforce_login_attempt(request: Request, email: str) -> None:
    """Ограничить попытки входа по паре IP + email (защита от перебора пароля)."""
    key = f"login:{_client_key(request)}:{(email or '').strip().lower()}"
    _enforce(
        login_limiter,
        key,
        settings.login_rate_limit_max,
        settings.login_rate_limit_window_seconds,
        "Слишком много попыток входа. Попробуйте позже.",
    )


def enforce_magic_verify_attempt(request: Request, email: str) -> None:
    """Ограничить попытки проверки magic-кода (6 цифр нельзя перебирать без лимита)."""
    key = f"magic-verify:{_client_key(request)}:{(email or '').strip().lower()}"
    _enforce(
        magic_verify_limiter,
        key,
        settings.magic_verify_rate_limit_max,
        settings.magic_verify_rate_limit_window_seconds,
        "Слишком много попыток ввода кода. Запросите новый код позже.",
    )


def rate_limit_tickets(request: Request) -> None:
    """Dependency для POST /api/tickets: 429 + Retry-After при превышении лимита."""
    limit = settings.rate_limit_tickets_max
    window = settings.rate_limit_tickets_window_seconds
    if limit <= 0 or window <= 0:
        return
    allowed, retry_after = ticket_limiter.check(_client_key(request), limit, window)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много запросов на покупку билета. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_magic(request: Request) -> None:
    """Dependency для POST /api/my/request-code: ограничение частоты запросов кода на почту."""
    limit = settings.magic_rate_limit_max
    window = settings.magic_rate_limit_window_seconds
    if limit <= 0 or window <= 0:
        return
    allowed, retry_after = magic_limiter.check(_client_key(request), limit, window)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много запросов кода. Попробуйте позже.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_ai(request: Request) -> None:
    """Dependency для POST /api/ai/concierge: защита LLM-бюджета от спама (in-memory по IP)."""
    limit = settings.ai_rate_limit_max
    window = settings.ai_rate_limit_window_seconds
    if limit <= 0 or window <= 0:
        return
    allowed, retry_after = ai_limiter.check(_client_key(request), limit, window)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Слишком много вопросов AI-консьержу. Попробуйте чуть позже.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_verify(request: Request) -> None:
    """Ограничить публичную проверку билетов и .ics (защита от перебора кодов)."""
    _enforce(
        verify_limiter,
        f"verify:{_client_key(request)}",
        settings.verify_rate_limit_max,
        settings.verify_rate_limit_window_seconds,
        "Слишком много проверок билетов. Попробуйте позже.",
    )
