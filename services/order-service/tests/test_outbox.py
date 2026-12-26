import pytest
from sqlalchemy import select

from karvan_common.timeutil import utcnow
from order_service.config import Settings
from order_service.db import Base, make_engine, make_session_factory
from order_service.models import OutboxEvent
from order_service.outbox import OutboxPublisher


class FakeChannel:
    def __init__(self, connection, fail=False):
        self.connection = connection
        self.fail = fail
        self.is_closed = False
        self.declared = []
        self.confirmed = False

    def exchange_declare(self, **kwargs):
        self.declared.append(kwargs)

    def confirm_delivery(self):
        self.confirmed = True

    def basic_publish(self, **kwargs):
        if self.fail:
            raise RuntimeError("broker unavailable")
        self.connection.published.append(kwargs)


class FakeConnection:
    def __init__(self, fail=False):
        self.fail = fail
        self.is_closed = False
        self.published = []
        self.closed = False
        self.created_channels = 0

    def channel(self):
        self.created_channels += 1
        return FakeChannel(self, fail=self.fail)

    def close(self):
        self.closed = True
        self.is_closed = True


@pytest.fixture()
def session_factory(tmp_path):
    engine = make_engine(f"sqlite+pysqlite:///{tmp_path.as_posix()}/outbox.db")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()


def seed_event(factory):
    now = utcnow()
    with factory() as session:
        event = OutboxEvent(
            id="evt_one",
            event_type="order.paid",
            payload={
                "event_id": "evt_one",
                "event_type": "order.paid",
                "occurred_at": "2026-01-01T00:00:00Z",
                "data": {"order_id": "ord_one"},
            },
            created_at=now,
        )
        session.add(event)
        session.commit()


def make_publisher(factory, connection):
    return OutboxPublisher(
        factory,
        "amqp://guest:guest@localhost:5672/%2F",
        poll_interval=0.05,
        connection_factory=lambda: connection,
        sleep=lambda _: None,
    )


def test_flush_publishes_pending_event_once(session_factory):
    seed_event(session_factory)
    connection = FakeConnection()
    publisher = make_publisher(session_factory, connection)

    assert publisher.flush_once() == 1
    assert len(connection.published) == 1
    sent = connection.published[0]
    assert sent["exchange"] == "karvan.events"
    assert sent["routing_key"] == "order.paid"
    assert sent["mandatory"] is True
    assert sent["properties"].message_id == "evt_one"
    assert sent["properties"].delivery_mode == 2
    assert b'"order_id":"ord_one"' in sent["body"]
    assert connection.created_channels == 1

    with session_factory() as session:
        event = session.scalar(select(OutboxEvent))
        assert event.published_at is not None
        assert event.attempts == 1
        assert event.last_error is None

    assert publisher.flush_once() == 0
    assert len(connection.published) == 1


def test_failed_publish_stays_pending_and_records_attempt(session_factory):
    seed_event(session_factory)
    connection = FakeConnection(fail=True)
    publisher = make_publisher(session_factory, connection)

    with pytest.raises(RuntimeError):
        publisher.flush_once()
    with session_factory() as session:
        event = session.scalar(select(OutboxEvent))
        assert event.published_at is None
        assert event.attempts == 1
        assert "broker unavailable" in event.last_error
    assert len(connection.published) == 0


def test_publisher_publishes_in_background_and_stops(session_factory, monkeypatch):
    seed_event(session_factory)
    connection = FakeConnection()
    publisher = make_publisher(session_factory, connection)
    publisher.start()
    import time

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and not connection.published:
        time.sleep(0.02)
    publisher.stop()
    assert len(connection.published) == 1
    with session_factory() as session:
        assert session.scalar(select(OutboxEvent)).published_at is not None
