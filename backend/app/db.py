from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session

from app.config import get_settings

_ENGINE_CACHE: dict[str, Engine] = {}


class Base(DeclarativeBase):
    pass


def get_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().resolved_database_url()
    engine = _ENGINE_CACHE.get(url)
    if engine is None:
        engine = create_engine(url, pool_pre_ping=True)
        _ENGINE_CACHE[url] = engine
    return engine


def dispose_engines() -> None:
    for engine in _ENGINE_CACHE.values():
        engine.dispose()
    _ENGINE_CACHE.clear()


def get_db() -> Generator[Session, None, None]:
    with Session(get_engine()) as session:
        yield session


def check_database_health() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
