#!/usr/bin/env python3
"""Собрать чистый архив поставки Date Party для Space/жюри.

Исключает реальные .env, БД, загруженные файлы, QR/письма, кэши, бэкапы и старые
черновики. Проверяет, что в архиве только нужные файлы.

    python scripts/package_submission.py
    python scripts/package_submission.py --output dist/dateparty-submission.zip
    python scripts/package_submission.py --check
"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
import zipfile
from pathlib import Path

EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
    "backups",
    "uploads",
    "qr_codes",
    "emails",
    ".idea",
    ".vscode",
}
EXCLUDED_FILE_NAMES = {
    ".env",
    "README.txt",
    "PLAN.md",
}
EXCLUDED_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".db",
    ".sqlite3",
    ".sqlite",
    ".log",
)
REQUIRED_FILES = {
    "README.md",
    "docker-compose.yml",
    "Dockerfile",
    "nginx.conf",
    "index.html",
    "event.html",
    "my.html",
    "admin.html",
    "checkin.html",
    "backend/requirements.txt",
    "backend/requirements-dev.txt",
    "backend/app/main.py",
    "backend/tests/test_appsec_probe.py",
    "backend/.env.example",
    "backend/.env.production.example",
    ".env.example",
    ".env.production.example",
    "docs/PRODUCTION.md",
    "docs/JUDGE_QA.md",
    "scripts/package_submission.py",
    "scripts/backup_db.py",
    "scripts/restore_db.py",
}


def is_excluded(rel: Path) -> bool:
    parts = rel.parts
    if any(part in EXCLUDED_DIRS for part in parts[:-1]):
        return True
    name = rel.name
    if name in EXCLUDED_FILE_NAMES:
        return True
    if name.startswith(".env.") and not name.endswith(".example"):
        return True
    if name.endswith(EXCLUDED_SUFFIXES):
        return True
    return False


def iter_files(repo: Path):
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(d for d in dirnames if d not in EXCLUDED_DIRS)
        current = Path(dirpath)
        for filename in sorted(filenames):
            path = current / filename
            rel = path.relative_to(repo)
            if not is_excluded(rel):
                yield path, rel


def validate_entries(names: list[str]) -> list[str]:
    problems: list[str] = []
    name_set = set(names)
    for required in sorted(REQUIRED_FILES):
        if required not in name_set:
            problems.append(f"missing required file: {required}")
    for name in names:
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            problems.append(f"unsafe archive path: {name}")
        elif is_excluded(rel):
            problems.append(f"forbidden artifact in archive: {name}")
        if rel.name == ".env" or (
            rel.name.startswith(".env.") and not rel.name.endswith(".example")
        ):
            problems.append(f"secret env in archive: {name}")
    return problems


def build_archive(repo: Path, output: Path) -> list[str]:
    output.parent.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path, rel in iter_files(repo):
            arcname = rel.as_posix()
            zf.write(path, arcname)
            names.append(arcname)
    return names


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать чистый архив Date Party")
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--output", default="dist/dateparty-submission.zip")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Только собрать во временный файл и проверить состав (для CI)",
    )
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    if not repo.is_dir():
        print(f"Каталог проекта не найден: {repo}", file=sys.stderr)
        return 2

    if args.check:
        with tempfile.TemporaryDirectory(prefix="dp-package-check-") as tmp:
            target = Path(tmp) / "submission.zip"
            names = build_archive(repo, target)
            problems = validate_entries(names)
            if problems:
                print("Проверка поставки не пройдена:", file=sys.stderr)
                for problem in problems:
                    print(f" - {problem}", file=sys.stderr)
                return 1
            print(f"OK: архив поставки чистый, файлов: {len(names)}")
            return 0

    output = Path(args.output)
    if not output.is_absolute():
        output = repo / output
    names = build_archive(repo, output)
    problems = validate_entries(names)
    if problems:
        output.unlink(missing_ok=True)
        print("Проверка поставки не пройдена:", file=sys.stderr)
        for problem in problems:
            print(f" - {problem}", file=sys.stderr)
        return 1
    print(f"Архив поставки: {output}")
    print(f"Файлов: {len(names)}, размер: {output.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
