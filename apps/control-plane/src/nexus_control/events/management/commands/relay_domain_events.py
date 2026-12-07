"""Publish outbox domain events to Kafka until stopped (or once with --once)."""

from __future__ import annotations

import signal
import time
from typing import Any

import structlog
from django.core.management.base import BaseCommand, CommandError, CommandParser

from nexus_control.config import get_settings
from nexus_control.events.services import kafka_producer, relay_once

logger = structlog.get_logger(__name__)


class Command(BaseCommand):
    help = "Relay domain events from the transactional outbox to Kafka (ADR-0037)."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--once", action="store_true", help="Publish due events once and exit.")
        parser.add_argument(
            "--interval", type=float, default=1.0, help="Idle poll interval in seconds."
        )

    def handle(self, *args: Any, **options: Any) -> None:
        bootstrap = get_settings().kafka_bootstrap
        if not bootstrap:
            raise CommandError("NEXUS_KAFKA_BOOTSTRAP is not set; there is nothing to relay to.")
        producer = kafka_producer(bootstrap)
        if options["once"]:
            self.stdout.write(f"Published {relay_once(producer)} event(s).")
            return
        stopping = False

        def stop(*_args: object) -> None:
            nonlocal stopping
            stopping = True

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        logger.info("domain_event_relay_started", bootstrap=bootstrap)
        while not stopping:
            try:
                published = relay_once(producer)
            except Exception as exc:  # noqa: BLE001 - the relay survives database or broker outages
                logger.warning("domain_event_relay_failed", error=repr(exc)[:300])
                published = 0
            if not published:
                time.sleep(options["interval"])
        producer.flush(10)
