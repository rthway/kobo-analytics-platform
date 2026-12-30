"""Database engine and the transaction-scoped settings that drive row-level security.

Every transaction starts with no visible personal records. `set_scope` opens exactly the
organisations a user is assigned to; `set_system` is only used by background jobs that do
their own scope checks.
"""

import uuid
from collections.abc import Iterable, Iterator
from functools import lru_cache

from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.common.config import get_settings


class Base(DeclarativeBase):
    pass


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.database_url,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


@lru_cache
def session_factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


def _apply(target: Session | Connection, info: dict) -> None:
    target.execute(
        text("SELECT set_config('app.scope', :scope, true), set_config('app.system', :system, true)"),
        {
            "scope": "{" + ",".join(str(i) for i in info.get("scope", ())) + "}",
            "system": "on" if info.get("system") else "off",
        },
    )


@event.listens_for(Session, "after_begin")
def _after_begin(session: Session, transaction: object, connection: Connection) -> None:
    # Settings are transaction-local, so they must be re-applied whenever one begins.
    _apply(connection, session.info)


def set_scope(session: Session, organization_ids: Iterable[uuid.UUID]) -> None:
    session.info["scope"] = tuple(organization_ids)
    session.info["system"] = False
    _apply(session, session.info)


def system_session() -> Session:
    session = session_factory()()
    session.info["system"] = True
    return session


def get_db() -> Iterator[Session]:
    with session_factory()() as session:
        yield session
