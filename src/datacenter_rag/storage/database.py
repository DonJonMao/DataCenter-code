from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from datacenter_rag.config import DatabaseSettings


class DatabaseManager:
    def __init__(self, settings: DatabaseSettings) -> None:
        self.settings = settings
        connect_args = {"check_same_thread": False} if settings.url.startswith("sqlite") else {}
        self.engine: Engine = create_engine(
            settings.url,
            echo=settings.echo,
            pool_pre_ping=settings.pool_pre_ping,
            connect_args=connect_args,
        )

    def init_db(self) -> None:
        SQLModel.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Session:
        with Session(self.engine) as session:
            yield session
