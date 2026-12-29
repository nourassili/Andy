"""Create the application session factory once and use a session per unit of work."""

from sqlalchemy import URL, create_engine, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from andy.config import load_environment


def database_url(*, direct: bool = False) -> URL:
    key = "DATABASE_DIRECT_URL" if direct else "DATABASE_URL"
    value = load_environment().get(key, "").strip()
    if not value:
        raise ValueError(f"Set {key} in .env or the environment")
    try:
        url = make_url(value)
    except (ArgumentError, ValueError):
        raise ValueError(f"Invalid PostgreSQL URL in {key}") from None
    if url.drivername not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ValueError(f"Expected a PostgreSQL URL in {key}")
    return url.set(drivername="postgresql+psycopg")


def create_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        database_url(),
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={"prepare_threshold": None},
    )
    return sessionmaker(bind=engine)
