import json
import threading
import time

import pika
import pytest

from notification_test_helpers import metric_value, paid_event
from notification_service.consumer import NotificationConsumer
from notification_service.service import NotificationStoreError
from notification_service.topology import (
    CONSUMED_EVENT_TYPES,
    DEAD_LETTER_EXCHANGE,
    DEAD_LETTER_QUEUE,
    DEAD_LETTER_ROUTING_KEY,
    EVENTS_EXCHANGE,
    NOTIFICATIONS_QUEUE,
    PREFETCH_COUNT,
    declare_topology,
)


class RecordingChannel:
    def __init__(self):
        self.exchanges = []
        self.queues = []
        self.binds = []
        self.qos = []
        self.consumes = []

    def exchange_declare(self, **kwargs):
        self.exchanges.append(kwargs)

    def queue_declare(self, **kwargs):
        self.queues.append(kwargs)

    def queue_bind(self, **kwargs):
        self.binds.append(kwargs)

    def basic_qos(self, **kwargs):
        self.qos.append(kwargs)

    def basic_consume(self, **kwargs):
        self.consumes.append(kwargs)


class AckChannel:
    def __init__(self):
        self.acks = []
        self.nacks = []

    def basic_ack(self, delivery_tag, multiple=False):
        self.acks.append(delivery_tag)

    def basic_nack(self, delivery_tag, multiple=False, requeue=False):
        self.nacks.append((delivery_tag, requeue))


class Method:
    def __init__(self, delivery_tag):
        self.delivery_tag = delivery_tag


class DummyProcessor:
    def __init__(self, *, result=True, error=None, received=None):
        self.result = result
        self.error = error
        self.received = received
        self.envelopes = []

    def handle_envelope(self, envelope):
        self.envelopes.append(envelope)
        if self.received is not None:
            self.received.set()
        if self.error is not None:
            raise self.error
        return self.result


def make_consumer(processor):
    return NotificationConsumer(
        processor,
        rabbitmq_url="amqp://karvan:karvan@localhost:5672/%2F",
        reconnect_seconds=0.01,
        requeue_delay_seconds=0.0,
        poll_seconds=0.01,
    )


def deliver(consumer, channel, body, delivery_tag=1):
    if isinstance(body, dict):
        body = json.dumps(body).encode("utf-8")
    consumer._on_message(channel, Method(delivery_tag), None, body)


def test_declare_topology_matches_the_event_contract():
    channel = RecordingChannel()

    declare_topology(channel)

    exchanges = {item["exchange"]: item for item in channel.exchanges}
    assert set(exchanges) == {EVENTS_EXCHANGE, DEAD_LETTER_EXCHANGE}
    assert exchanges[EVENTS_EXCHANGE]["exchange_type"] == "topic"
    assert exchanges[EVENTS_EXCHANGE]["durable"] is True
    assert exchanges[DEAD_LETTER_EXCHANGE]["exchange_type"] in ("direct", "topic")
    assert exchanges[DEAD_LETTER_EXCHANGE]["durable"] is True

    queues = {item["queue"]: item for item in channel.queues}
    assert set(queues) == {NOTIFICATIONS_QUEUE, DEAD_LETTER_QUEUE}
    assert queues[NOTIFICATIONS_QUEUE]["durable"] is True
    assert queues[NOTIFICATIONS_QUEUE]["arguments"] == {
        "x-dead-letter-exchange": "karvan.dlx",
        "x-dead-letter-routing-key": "notifications.dead",
    }
    assert queues[DEAD_LETTER_QUEUE]["durable"] is True

    binds = {(item["queue"], item["exchange"], item["routing_key"]) for item in channel.binds}
    assert (NOTIFICATIONS_QUEUE, EVENTS_EXCHANGE, "order.paid") in binds
    assert (NOTIFICATIONS_QUEUE, EVENTS_EXCHANGE, "order.payment_failed") in binds
    assert (DEAD_LETTER_QUEUE, DEAD_LETTER_EXCHANGE, DEAD_LETTER_ROUTING_KEY) in binds
    assert len(binds) == 3
    assert CONSUMED_EVENT_TYPES == ("order.paid", "order.payment_failed")
    assert PREFETCH_COUNT == 10


def test_on_message_acks_successful_processing():
    event = paid_event(event_id="evt_consumer_ack", order_id="ord_consumer_ack")
    processor = DummyProcessor(result=True)
    consumer = make_consumer(processor)
    channel = AckChannel()

    deliver(consumer, channel, event, delivery_tag=11)

    assert channel.acks == [11]
    assert channel.nacks == []
    assert processor.envelopes == [event]


def test_on_message_dead_letters_a_final_delivery_failure():
    processor = DummyProcessor(result=False)
    consumer = make_consumer(processor)
    channel = AckChannel()

    deliver(
        consumer,
        channel,
        paid_event(event_id="evt_consumer_fail", order_id="ord_consumer_fail"),
        delivery_tag=12,
    )

    assert channel.acks == []
    assert channel.nacks == [(12, False)]


def test_on_message_requeues_when_the_notification_store_is_unavailable():
    processor = DummyProcessor(error=NotificationStoreError("database is down"))
    consumer = make_consumer(processor)
    channel = AckChannel()

    deliver(
        consumer,
        channel,
        paid_event(event_id="evt_consumer_requeue", order_id="ord_consumer_requeue"),
        delivery_tag=13,
    )

    assert channel.acks == []
    assert channel.nacks == [(13, True)]


def test_on_message_dead_letters_unexpected_processing_errors():
    processor = DummyProcessor(error=RuntimeError("unexpected bug"))
    consumer = make_consumer(processor)
    channel = AckChannel()

    deliver(
        consumer,
        channel,
        paid_event(event_id="evt_consumer_bug", order_id="ord_consumer_bug"),
        delivery_tag=14,
    )

    assert channel.acks == []
    assert channel.nacks == [(14, False)]


@pytest.mark.parametrize("body", [b"not json", b"\xff\xfe", b"[1, 2, 3]", b'"text"'])
def test_on_message_dead_letters_non_object_or_unreadable_messages(body):
    processor = DummyProcessor(result=True)
    consumer = make_consumer(processor)
    channel = AckChannel()

    deliver(consumer, channel, body, delivery_tag=15)

    assert channel.acks == []
    assert channel.nacks == [(15, False)]
    assert processor.envelopes == []


class FakeBrokerChannel:
    def __init__(self, connection):
        self.connection = connection
        self.exchanges = []
        self.queues = []
        self.binds = []
        self.qos = []
        self.callback = None
        self.acks = []
        self.nacks = []

    def exchange_declare(self, **kwargs):
        self.exchanges.append(kwargs)

    def queue_declare(self, **kwargs):
        self.queues.append(kwargs)

    def queue_bind(self, **kwargs):
        self.binds.append(kwargs)

    def basic_qos(self, **kwargs):
        self.qos.append(kwargs)

    def basic_consume(self, **kwargs):
        self.callback = kwargs["on_message_callback"]

    def basic_ack(self, delivery_tag, multiple=False):
        self.acks.append(delivery_tag)

    def basic_nack(self, delivery_tag, multiple=False, requeue=False):
        self.nacks.append((delivery_tag, requeue))


def test_consumer_retries_until_connected_then_declares_topology_and_consumes(monkeypatch):
    attempts = {"count": 0}
    received = threading.Event()
    connections = []
    message = paid_event(event_id="evt_reconnect_001", order_id="ord_reconnect_001")

    class FakeConnection:
        def __init__(self, params):
            attempts["count"] += 1
            if attempts["count"] <= 2:
                raise pika.exceptions.AMQPConnectionError("broker is not ready yet")
            self.channel_obj = FakeBrokerChannel(self)
            self.is_open = True
            self.closed = False
            self.processed = 0
            connections.append(self)

        def channel(self):
            return self.channel_obj

        def process_data_events(self, time_limit=0):
            self.processed += 1
            if self.processed == 1 and self.channel_obj.callback is not None:
                self.channel_obj.callback(
                    self.channel_obj,
                    Method(77),
                    None,
                    json.dumps(message).encode("utf-8"),
                )
            time.sleep(min(time_limit, 0.01))

        def close(self):
            self.closed = True
            self.is_open = False

    monkeypatch.setattr(
        "notification_service.consumer.pika.BlockingConnection", FakeConnection
    )
    processor = DummyProcessor(result=True, received=received)
    consumer = make_consumer(processor)
    assert consumer.is_connected is False

    try:
        consumer.start()
        assert received.wait(3.0), "consumer never processed the queued message"

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not connections[0].channel_obj.acks:
            time.sleep(0.01)

        assert attempts["count"] == 3
        assert len(connections) == 1
        channel = connections[0].channel_obj
        assert channel.acks == [77]
        assert channel.nacks == []
        assert channel.qos == [{"prefetch_count": 10}]
        assert channel.callback is not None
        exchanges = {item["exchange"] for item in channel.exchanges}
        assert exchanges == {EVENTS_EXCHANGE, DEAD_LETTER_EXCHANGE}
        queue_names = {item["queue"] for item in channel.queues}
        assert queue_names == {NOTIFICATIONS_QUEUE, DEAD_LETTER_QUEUE}
        assert processor.envelopes == [message]
        assert consumer.is_connected is True
        assert metric_value("karvan_notification_consumer_up") == 1.0
    finally:
        consumer.stop()

    assert connections[0].closed is True
    assert consumer.is_connected is False
    assert metric_value("karvan_notification_consumer_up") == 0.0


def test_consumer_start_is_idempotent_and_stop_is_safe(monkeypatch):
    started = threading.Event()

    class IdleConnection:
        def __init__(self, params):
            self.channel_obj = FakeBrokerChannel(self)
            self.is_open = True
            self.closed = False

        def channel(self):
            return self.channel_obj

        def process_data_events(self, time_limit=0):
            started.set()
            time.sleep(min(time_limit, 0.01))

        def close(self):
            self.closed = True
            self.is_open = False

    monkeypatch.setattr(
        "notification_service.consumer.pika.BlockingConnection", IdleConnection
    )
    consumer = make_consumer(DummyProcessor(result=True))

    try:
        consumer.start()
        consumer.start()
        assert started.wait(3.0)
        assert consumer.is_connected is True
        assert metric_value("karvan_notification_consumer_up") == 1.0
    finally:
        consumer.stop()
        consumer.stop()

    assert consumer.is_connected is False
    assert metric_value("karvan_notification_consumer_up") == 0.0
