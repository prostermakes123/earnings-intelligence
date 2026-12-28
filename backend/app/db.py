from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import DATABASE_URL

SQLITE = DATABASE_URL.startswith("sqlite")
# timeout: paper agents run in parallel threads, so a writer waits up to 30 s for another's commit instead of failing
connect_args = {"check_same_thread": False, "timeout": 30} if SQLITE else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)

if SQLITE:
    @event.listens_for(engine, "connect")
    def _sqlite_wal(conn, _record) -> None:
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")  # readers no longer block on a writer
        cur.close()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create missing tables, then bring the schema to the latest Alembic revision.

    A database without Alembic history (new, or created by an earlier version that used create_all only)
    gets every current table and is stamped at the baseline; afterwards only migrations change the schema."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from . import fin_models, models, providers  # noqa: F401  (register mappers)
    from .paper_trading import models as paper_models  # noqa: F401
    from .routers import news  # noqa: F401

    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    had_history = "alembic_version" in inspect(engine).get_table_names()
    if had_history:
        command.upgrade(cfg, "head")  # migrations first, so a revision that creates tables does not collide with create_all
        Base.metadata.create_all(bind=engine)
    else:
        Base.metadata.create_all(bind=engine)
        command.stamp(cfg, "head")
