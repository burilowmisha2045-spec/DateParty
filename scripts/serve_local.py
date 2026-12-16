#!/usr/bin/env python3
"""Локальный демо-сервер без Docker/Nginx.

Раздаёт статику фронтенда и проксирует /api, /uploads и /og в FastAPI на :8000.
Так frontend и API находятся на одном origin, как в production за Nginx — не нужен CORS.

Запуск из корня проекта (при уже запущенном API на 127.0.0.1:8000):
    python scripts/serve_local.py

Открыть: http://127.0.0.1:8080/
"""
from __future__ import annotations

import argparse
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "content-length",
    "content-encoding",
}
METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"]


def create_app(api_base: str) -> FastAPI:
    app = FastAPI(title="Date Party local demo", docs_url=None, redoc_url=None)
    client = httpx.AsyncClient(base_url=api_base.rstrip("/"), timeout=90.0, follow_redirects=False)

    async def proxy(request: Request, upstream_path: str) -> Response:
        headers = {k: v for k, v in request.headers.items() if k.lower() not in HOP_BY_HOP}
        body = await request.body()
        upstream = await client.request(
            request.method,
            upstream_path,
            params=request.query_params,
            headers=headers,
            content=body,
        )
        response_headers = {
            k: v for k, v in upstream.headers.items() if k.lower() not in HOP_BY_HOP
        }
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            headers=response_headers,
            media_type=upstream.headers.get("content-type"),
        )

    @app.api_route("/api/{path:path}", methods=METHODS)
    async def api_proxy(request: Request, path: str):
        return await proxy(request, f"/api/{path}")

    @app.api_route("/uploads/{path:path}", methods=METHODS)
    async def uploads_proxy(request: Request, path: str):
        return await proxy(request, f"/uploads/{path}")

    @app.api_route("/og/{path:path}", methods=METHODS)
    async def og_proxy(request: Request, path: str):
        return await proxy(request, f"/og/{path}")

    # Отдаём только файлы фронтенда, не корень проекта: .env/БД/backend наружу не торчат.
    html_pages = {
        "/": "index.html",
        "/index.html": "index.html",
        "/event.html": "event.html",
        "/my.html": "my.html",
        "/admin.html": "admin.html",
        "/checkin.html": "checkin.html",
    }

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(ROOT / "index.html")

    for route in ("/index.html", "/event.html", "/my.html", "/admin.html", "/checkin.html"):

        def _make_handler(filename: str):
            async def _html():
                return FileResponse(ROOT / filename, media_type="text/html; charset=utf-8")

            return _html

        app.add_api_route(route, _make_handler(html_pages[route]), methods=["GET"], include_in_schema=False)

    app.mount("/css", StaticFiles(directory=str(ROOT / "css")), name="css")
    app.mount("/js", StaticFiles(directory=str(ROOT / "js")), name="js")
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Локальный frontend + proxy к Date Party API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    args = parser.parse_args()

    import uvicorn

    uvicorn.run(create_app(args.api), host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
