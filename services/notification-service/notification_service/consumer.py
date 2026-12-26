from __future__ import annotations

import json
import logging
import threading
from typing import Any

import pika

from notification_service.metrics import CONSUMER_UP
from notification_service.service import NotificationService, NotificationStoreError
from notification_service.topology import (
    NOTIFICATIONS_QUEUE,
    PREFETCH_COUNT,
    declare_topology,
)

log = logging.getLogger("notification_service.consumer")


class NotificationConsumer:
    def __init__(
        self,
        processor: NotificationService,
        *,
        rabbitmq_url: str,
        reconnect_seconds: float = 2.0,
        requeue_delay_seconds: float = 1.0,
        poll_seconds: float = 0.5,
    ) -> None:
        self._processor = processor
        self._url = rabbitmq_url
        self._reconnect_seconds = reconnect_seconds
        self._requeue_delay_seconds = requeue_delay_seconds
        self._poll_seconds = poll_seconds
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._connected = False
        CONSUMER_UP.set(0)

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name="notification-consumer", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)
        self._thread = None
        self._set_connected(False)

    def _set_connected(self, connected: bool) -> None:
        self._connected = connected
        CONSUMER_UP.set(1 if connected else 0)

    def _open_connection(self) -> pika.BlockingConnection:
        params = pika.URLParameters(self._url)
        params.socket_timeout = 5
        params.blocked_connection_timeout = 10
        return pika.BlockingConnection(params)

    def _run(self) -> None:
        while not self._stop.is_set():
            connection: pika.BlockingConnection | None = None
            try:
                connection = self._open_connection()
                channel = connection.channel()
                declare_topology(channel)
                channel.basic_qos(prefetch_count=PREFETCH_COUNT)
                channel.basic_consume(
                    queue=NOTIFICATIONS_QUEUE,
                    on_message_callback=self._on_message,
                    auto_ack=False,
                )
                self._set_connected(True)
                log.info(
                    "consumer connected queue=%s prefetch=%d", NOTIFICATIONS_QUEUE, PREFETCH_COUNT
                )
                while not self._stop.is_set():
                    connection.process_data_events(time_limit=self._poll_seconds)
            except Exception as exc:
                if not self._stop.is_set():
                    log.warning(
                        "consumer connection error: %s: %s", type(exc).__name__, exc
                    )
            finally:
                self._set_connected(False)
                if connection is not None:
                    try:
                        if connection.is_open:
                            connection.close()
                    except Exception:
                        log.debug("error while closing consumer connection", exc_info=True)
            if not self._stop.is_set():
                self._stop.wait(self._reconnect_seconds)
        self._set_connected(False)
        log.info("consumer stopped")

    def _on_message(self, channel: Any, method: Any, properties: Any, body: bytes) -> None:
        delivery_tag = method.delivery_tag
        try:
            envelope = json.loads(body.decode("utf-8"))
        except Exception:
            log.warning("dead-lettering unreadable message delivery_tag=%s", delivery_tag)
            channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=False)
            return
        if not isinstance(envelope, dict):
            log.warning("dead-lettering non-object message delivery_tag=%s", delivery_tag)
            channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=False)
            return
        try:
            should_ack = self._processor.handle_envelope(envelope)
        except NotificationStoreError:
            log.warning(
                "notification store unavailable; requeueing delivery_tag=%s",
                delivery_tag,
                exc_info=True,
            )
            # A short pause keeps a database outage from becoming a tight redelivery loop.
            self._stop.wait(self._requeue_delay_seconds)
            channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=True)
            return
        except Exception:
            log.exception(
                "unexpected error handling delivery_tag=%s; dead-lettering", delivery_tag
            )
            channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=False)
            return
        if should_ack:
            channel.basic_ack(delivery_tag=delivery_tag)
        else:
            channel.basic_nack(delivery_tag=delivery_tag, multiple=False, requeue=False)
