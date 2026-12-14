"""The database: PostgreSQL on the server (DATABASE_URL), SQLite on a laptop and in tests.

    with session() as db:   # commits at the end, rolls back on an error
        db.add(...)
"""

from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import settings


@lru_cache(maxsize=8)
def _engine_for(url: str) -> Engine:
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(eng, "connect")
        def _fk_on(con, _):  # noqa: ANN001
            con.execute("PRAGMA foreign_keys=ON")

        return eng
    return create_engine(url, pool_size=10, max_overflow=10, pool_pre_ping=True, pool_recycle=1800)


def engine() -> Engine:
    eng = _engine_for(settings().database_url)
    _ready(eng)
    return eng


_made: set[int] = set()


def _ready(eng: Engine) -> None:
    """Create any table that is missing (first start, or a table added in an update)."""
    if id(eng) in _made:
        return
    from . import models  # noqa: F401 - registers the tables

    models.Base.metadata.create_all(eng)
    _made.add(id(eng))


_makers: dict[int, sessionmaker] = {}


@contextmanager
def session():
    eng = engine()
    maker = _makers.get(id(eng)) or _makers.setdefault(id(eng), sessionmaker(bind=eng, expire_on_commit=False))
    db: Session = maker()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
