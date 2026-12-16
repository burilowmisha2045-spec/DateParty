"""Шифрование чувствительных полей на уровне приложения (AES-256-GCM).

Ключ берётся из FIELD_ENCRYPTION_KEY; если он не задан — из SECRET_KEY с разделением
контекста. Ключ хранится только в окружении/секрет-хранилище и не попадает в дамп БД.
Старые незашифрованные значения читаются как есть (обратная совместимость).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.types import JSON, Text, TypeDecorator

from app.config import settings

_PREFIX = "enc:v1:"
_NONCE_BYTES = 12


def _field_key() -> bytes:
    raw = (settings.field_encryption_key or settings.secret_key).encode("utf-8")
    return hashlib.sha256(b"dateparty:field-encryption:v1:" + raw).digest()


def encrypt_text(value: str) -> str:
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_field_key()).encrypt(nonce, value.encode("utf-8"), None)
    return _PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")


def decrypt_text(value: str) -> str:
    if not value.startswith(_PREFIX):
        return value
    raw = base64.urlsafe_b64decode(value[len(_PREFIX):].encode("ascii"))
    nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    plaintext = AESGCM(_field_key()).decrypt(nonce, ciphertext, None)
    return plaintext.decode("utf-8")


class EncryptedText(TypeDecorator):
    """Text-колонка, которая прозрачно шифруется AES-GCM при записи и расшифровывается при чтении."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        return encrypt_text(str(value))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return decrypt_text(str(value))


class EncryptedJSON(TypeDecorator):
    """JSON-колонка (например, participants), хранящая зашифрованную строку."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return encrypt_text(payload)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        if isinstance(value, str):
            return json.loads(decrypt_text(value))
        return value
