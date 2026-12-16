#!/usr/bin/env python3
"""Восстановление PostgreSQL из pg_dump, созданного scripts/backup_db.py.

ОСТАНОВИТ текущий API и перезапишет объекты БД (pg_restore --clean --if-exists).
Запуск только осознанно, на сервере из корня проекта:
    python scripts/restore_db.py backups/dateparty-20261216T120000Z.dump --yes
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser(description="Восстановить БД Date Party из бэкапа")
    parser.add_argument("backup", help="Путь к .dump или .dump.gpg")
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Подтвердить перезапись данных (без флага скрипт ничего не делает)",
    )
    args = parser.parse_args()

    backup = Path(args.backup).expanduser().resolve()
    if not backup.is_file():
        print(f"Файл бэкапа не найден: {backup}", file=sys.stderr)
        return 2
    if not args.yes:
        print("Отказ: восстановление перезапишет БД. Добавьте --yes для подтверждения.", file=sys.stderr)
        return 2

    temp_path: Path | None = None
    restore_path = backup
    if backup.suffix == ".gpg":
        fd, temp_name = tempfile.mkstemp(prefix="dateparty-restore-", suffix=".dump")
        os.close(fd)
        temp_path = Path(temp_name)
        try:
            subprocess.run(
                ["gpg", "--batch", "--yes", "--output", str(temp_path), "--decrypt", str(backup)],
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            temp_path.unlink(missing_ok=True)
            print(f"Ошибка расшифровки gpg: {exc}", file=sys.stderr)
            return 1
        restore_path = temp_path

    api_stopped = False
    try:
        subprocess.run(["docker", "compose", "stop", "api"], cwd=ROOT, check=True)
        api_stopped = True
        restore_cmd = [
            "docker",
            "compose",
            "exec",
            "-T",
            "db",
            "sh",
            "-c",
            'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner',
        ]
        with restore_path.open("rb") as stream:
            subprocess.run(restore_cmd, cwd=ROOT, stdin=stream, check=True)
        print(f"База восстановлена из {backup.name}")
        return 0
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Ошибка восстановления: {exc}", file=sys.stderr)
        return 1
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        if api_stopped:
            subprocess.run(["docker", "compose", "start", "api"], cwd=ROOT, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
