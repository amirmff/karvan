from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from notification_test_helpers import FakeSender
from notification_service.db import Base
from notification_service.service import NotificationService


@pytest.fixture
def engine():
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    yield test_engine
    Base.metadata.drop_all(test_engine)
    test_engine.dispose()


@pytest.fixture
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@pytest.fixture
def sender():
    return FakeSender()


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def processor(session_factory, sender, sleeps):
    return NotificationService(
        session_factory,
        sender,
        from_address="Karvan <orders@karvan.local>",
        max_attempts=3,
        retry_base_seconds=0.3,
        sleep=sleeps.append,
    )
