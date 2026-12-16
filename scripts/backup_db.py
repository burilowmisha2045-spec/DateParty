#!/usr/bin/env python3
"""Шифрованный/обычный бэкап PostgreSQL из docker-compose стека Date Party.

Запуск на сервере из корня проекта:
    python scripts/backup_db.py
    BACKUP_GPG_RECIPIENT=ops@example.com python scripts/backup_db.py

Требуется Docker Compose v2 и (опционально) gpg в PATH.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Сделать pg_dump базы Date Party")
    parser.add_argument(
        "--output-dir",
        default=os.environ.get("BACKUP_DIR", str(ROOT / "backups")),
        help="Каталог для файлов бэкапа (по умолчанию ./backups)",
    )
    parser.add_argument(
        "--keep-days",
        type=int,
        default=int(os.environ.get("BACKUP_RETENTION_DAYS", "14")),
        help="Удалять файлы dateparty-*.dump* старше N дней (0 = не удалять)",
    )
    parser.add_argument(
        "--gpg-recipient",
        default=os.environ.get("BACKUP_GPG_RECIPIENT", ""),
        help="Если задан — шифровать бэкап через gpg --encrypt --recipient",
    )
    args = parser.parse_args()

    out_dir = Path(args.output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw_path = out_dir / f"dateparty-{stamp}.dump"

    # Имена БД/пользователя берём из окружения самого контейнера db, а не с хоста.
    dump_cmd = [
        "docker",
        "compose",
        "exec",
        "-T",
        "db",
        "sh",
        "-c",
        'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom --no-owner',
    ]
    try:
        with raw_path.open("wb") as stream:
            subprocess.run(dump_cmd, cwd=ROOT, stdout=stream, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raw_path.unlink(missing_ok=True)
        print(f"Ошибка pg_dump: {exc}", file=sys.stderr)
        return 1

    result_path = raw_path
    if args.gpg_recipient:
        encrypted = out_dir / f"{raw_path.name}.gpg"
        try:
            subprocess.run(
                [
                    "gpg",
                    "--batch",
                    "--yes",
                    "--encrypt",
                    "--recipient",
                    args.gpg_recipient,
                    "--output",
                    str(encrypted),
                    str(raw_path),
                ],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"Ошибка gpg: {exc}", file=sys.stderr)
            raw_path.unlink(missing_ok=True)
            return 1
        raw_path.unlink(missing_ok=True)
        result_path = encrypted

    if args.keep_days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=args.keep_days)
        for old in out_dir.glob("dateparty-*.dump*"):
            if datetime.fromtimestamp(old.stat().st_mtime, timezone.utc) < cutoff:
                old.unlink(missing_ok=True)

    print(f"Backup создан: {result_path} ({result_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
