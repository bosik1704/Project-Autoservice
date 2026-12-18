"""HTML-сторінки застосунку (Jinja2, автоекранування увімкнене)."""
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.api.services import build_service_detail, get_now
from app.db import get_db

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

router = APIRouter(include_in_schema=False)

STATUS_LABELS = {"open": "Відчинено", "closed": "Зачинено", "unknown": "Графік невідомий"}


def safe_website(url: str | None) -> str | None:
    """Повертає URL лише для схем http/https (захист від `javascript:` тощо)."""
    if not url:
        return None
    parts = urlsplit(url.strip())
    if parts.scheme in ("http", "https") and parts.netloc:
        return url.strip()
    return None


def tel_href(phone: str | None) -> str | None:
    """Номер для посилання `tel:` (лише цифри, плюс, перший телефон зі списку)."""
    if not phone:
        return None
    first = phone.split(";")[0].split(",")[0]
    cleaned = "".join(ch for ch in first if ch.isdigit() or ch == "+")
    return cleaned or None


def primary_icon(codes: set[str]) -> str:
    """Іконка основного виду: лише автомийка → drop; шиномонтаж без ремонту → tyre; інакше wrench."""
    if codes and codes <= {"car_wash"}:
        return "drop"
    if "tyres" in codes and "repair" not in codes:
        return "tyre"
    return "wrench"


@router.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    """Головна: пошук найближчого сервісу."""
    return templates.TemplateResponse(request, "index.html", {"page": "index"})


@router.get("/about", response_class=HTMLResponse)
def about(request: Request) -> HTMLResponse:
    """Сторінка «Про проєкт»."""
    return templates.TemplateResponse(request, "about.html", {"page": "about"})


@router.get("/service/{service_id}", response_class=HTMLResponse)
def service_page(
    request: Request,
    service_id: str,
    db: Session = Depends(get_db),
    now: datetime = Depends(get_now),
) -> HTMLResponse:
    """Сторінка сервісу; для невідомого id — HTML 404."""
    detail = (
        build_service_detail(db, int(service_id), now)
        if service_id.isascii() and service_id.isdigit()
        else None
    )
    if detail is None:
        return templates.TemplateResponse(request, "404.html", {"page": ""}, status_code=404)
    is_user = getattr(detail, "source", "osm") == "user"
    created = getattr(detail, "created_at", None)
    ctx = {
        "page": "service",
        "is_user": is_user,
        "added_at": created.strftime("%d.%m.%Y") if is_user and hasattr(created, "strftime") else None,
        "s": detail,
        "status_label": STATUS_LABELS[detail.open_status],
        "website_url": safe_website(detail.website),
        "phone_href": tel_href(detail.phone),
        "primary_icon": primary_icon({t.code for t in detail.types}),
    }
    return templates.TemplateResponse(request, "service.html", ctx)
