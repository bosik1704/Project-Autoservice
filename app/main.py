"""Створення FastAPI-застосунку."""
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import health, reference, services
from app.db import init_db
from app.logging_privacy import install_access_log_filter
from app.web import routes as web_routes


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Під час старту створює таблиці БД і вмикає маскування координат в access-логу."""
    install_access_log_filter()
    init_db()
    yield


async def unhandled_error(_request: Request, _exc: Exception) -> JSONResponse:
    """Непередбачена помилка: JSON без деталей (трасування лишається в логах сервера)."""
    return JSONResponse(status_code=500, content={"detail": "Внутрішня помилка сервера"})


async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
    """HTTP-помилки: для /api — JSON, для сторінок — HTML 404; інші коди зберігають свої деталі."""
    is_api = request.url.path.startswith("/api")
    if exc.status_code == 404 and exc.detail == "Not Found":
        # маршрут не знайдено (а не бізнес-404 з власним повідомленням)
        if is_api:
            return JSONResponse(status_code=404, content={"detail": "Ресурс не знайдено"})
        return web_routes.templates.TemplateResponse(
            request, "404.html", {"page": ""}, status_code=404
        )
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers
    )


def create_app() -> FastAPI:
    """Фабрика застосунку."""
    application = FastAPI(
        title="Пошук найближчого автосервісу — Львівська область",
        description=(
            "REST API для пошуку автосервісів Львівської області за відстанню, "
            "видами послуг і графіком роботи. Дані: OpenStreetMap (ODbL), GeoNames (CC BY 4.0)."
        ),
        version="0.4.0",
        lifespan=lifespan,
        openapi_tags=[
            {"name": "Сервіси", "description": "Пошук і картки автосервісів"},
            {"name": "Довідники", "description": "Види послуг і населені пункти"},
            {"name": "Службові", "description": "Стан сервера"},
        ],
    )
    application.add_exception_handler(Exception, unhandled_error)
    application.add_exception_handler(StarletteHTTPException, http_error)
    static_dir = Path(__file__).resolve().parent / "static"
    application.mount("/static", StaticFiles(directory=static_dir), name="static")
    application.include_router(web_routes.router)
    api_router = APIRouter(prefix="/api")
    api_router.include_router(health.router)
    api_router.include_router(services.router)
    api_router.include_router(reference.router)
    application.include_router(api_router)
    return application


app = create_app()
