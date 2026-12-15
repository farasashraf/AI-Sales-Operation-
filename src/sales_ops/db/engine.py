"""SQLAlchemy 2.0 engine and session factory configuration."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from sales_ops.db.models import Base


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy Engine tuned for SQLite (local/test) or PostgreSQL (prod)."""
    if database_url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in database_url:
            kwargs["poolclass"] = StaticPool
        return create_engine(database_url, **kwargs)
    return create_engine(database_url, pool_pre_ping=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured sessionmaker bound to `engine`."""
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create all database tables if they do not exist."""
    Base.metadata.create_all(engine)
