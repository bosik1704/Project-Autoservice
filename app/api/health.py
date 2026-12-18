"""GET /api/health — перевірка стану сервера й БД."""
from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db
from app.schemas import HealthResponse

router = APIRouter(tags=["Службові"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Перевірка стану сервера",
    responses={503: {"model": HealthResponse, "description": "БД недоступна"}},
)
def health(response: Response, db: Session = Depends(get_db)) -> HealthResponse:
    """Виконує `SELECT 1` через сесію БД."""
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(status="error", database="error")
    return HealthResponse(status="ok", database="ok")
