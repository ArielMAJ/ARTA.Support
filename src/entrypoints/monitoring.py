from fastapi import APIRouter
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from src.config.env import Config
from src.database.engine import session
from src.exceptions.errors import Unavailable

router = APIRouter(tags=["Monitoring"])


@router.get("/health")
async def health() -> dict[str, str]:
    """It is running."""
    return {"status": "ok", "version": Config.VERSION}


@router.get("/ready")
async def ready() -> dict[str, str]:
    """What it needs works."""
    try:
        async with session() as db:
            await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        raise Unavailable() from None
    return {"status": "ok"}
