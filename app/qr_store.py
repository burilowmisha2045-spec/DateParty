"""Хранилище активных QR-кодов билетов.

Каждый купленный билет получает PNG-файл в папке QR_DIR (по умолчанию backend/qr_codes).
Файл живёт в папке, пока билет действителен: после успешного входа (check-in),
отмены билета или удаления события он удаляется. Восстановление билета возвращает файл.

Одноразовость входа гарантируется статусом билета в БД (см. admin_check_in),
а папка хранит только QR-коды билетов, которые ещё можно использовать.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.config import settings

_SAFE_CODE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def qr_dir() -> Path:
    path = Path(settings.qr_dir)
    if not path.is_absolute():
        path = Path(__file__).resolve().parent.parent / path
    return path


def qr_path(code: str) -> Path | None:
    """Путь к PNG-файлу активного QR по коду билета (None для недопустимого кода)."""
    code = (code or "").strip().upper()
    if not _SAFE_CODE.match(code):
        return None
    return qr_dir() / f"{code}.png"


def save_qr(code: str, png: bytes) -> Path | None:
    """Сохранить QR-код билета в папку активных QR."""
    path = qr_path(code)
    if path is None or not png:
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


def delete_qr(code: str) -> bool:
    """Удалить QR-код из папки (после входа/отмены). True — если файл был удалён."""
    path = qr_path(code)
    if path is None:
        return False
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def qr_exists(code: str) -> bool:
    path = qr_path(code)
    return bool(path and path.is_file())
