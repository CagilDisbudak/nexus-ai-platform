"""Background jobs on RabbitMQ through Celery (ADR-0006, ADR-0018).

Delivery is at least once: messages are acknowledged after the task finishes (`acks_late`), a worker that
dies returns its message to the queue, and tasks are idempotent (see `ingestion`). Jobs whose retry budget
is spent are rejected into a dead-letter queue for inspection; PostgreSQL keeps the user-visible status.
The API publishes by task name and never imports worker code paths that load models.
"""

from __future__ import annotations

import random
import uuid
from typing import Any, Protocol

from celery import Celery
from kombu.entity import Exchange, Queue

from nexus_knowledge.config import Settings

INGEST_QUEUE = "knowledge.ingest"
DEAD_LETTER_QUEUE = "knowledge.dead"
INGEST_TASK = "nexus_knowledge.ingest_version"
PURGE_DOCUMENT_TASK = "nexus_knowledge.purge_document"
PURGE_KNOWLEDGE_BASE_TASK = "nexus_knowledge.purge_knowledge_base"
INDEX_REPOSITORY_TASK = "nexus_knowledge.index_repository_version"
PURGE_REPOSITORY_TASK = "nexus_knowledge.purge_repository"
EVALUATE_TASK = "nexus_knowledge.run_evaluation"


def create_celery(settings: Settings) -> Celery:
    broker = settings.broker_url.get_secret_value() if settings.broker_url else "memory://"
    app = Celery("nexus_knowledge", broker=broker)
    exchange = Exchange("knowledge", type="direct", durable=True)
    dead_letters = Exchange("knowledge.dlx", type="direct", durable=True)
    app.conf.update(
        task_queues=(
            Queue(
                INGEST_QUEUE,
                exchange,
                routing_key=INGEST_QUEUE,
                durable=True,
                queue_arguments={
                    "x-dead-letter-exchange": "knowledge.dlx",
                    "x-dead-letter-routing-key": DEAD_LETTER_QUEUE,
                },
            ),
            Queue(DEAD_LETTER_QUEUE, dead_letters, routing_key=DEAD_LETTER_QUEUE, durable=True),
        ),
        task_default_queue=INGEST_QUEUE,
        task_default_exchange="knowledge",
        task_default_routing_key=INGEST_QUEUE,
        task_routes={"nexus_knowledge.*": {"queue": INGEST_QUEUE, "routing_key": INGEST_QUEUE}},
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        result_backend=None,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_time_limit=1800,
        task_soft_time_limit=1500,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"confirm_publish": True},
        worker_hijack_root_logger=False,
        worker_send_task_events=False,
    )
    return app


def retry_delay(retries: int) -> float:
    """Exponential backoff with jitter for job retries (seconds)."""
    # Jitter spreads retries; it has no security purpose.
    return float(min(300.0, 10.0 * 2**retries) * random.uniform(0.5, 1.0))  # noqa: S311  # nosec B311


class JobQueue(Protocol):
    def ingest(self, version_id: uuid.UUID, correlation_id: str) -> None: ...
    def purge_document(self, document_id: uuid.UUID) -> None: ...
    def purge_knowledge_base(self, knowledge_base_id: uuid.UUID) -> None: ...
    def index_repository(self, version_id: uuid.UUID, correlation_id: str) -> None: ...
    def purge_repository(self, repository_id: uuid.UUID) -> None: ...
    def evaluate(self, run_id: uuid.UUID, correlation_id: str) -> None: ...


class CeleryJobQueue:
    def __init__(self, app: Celery) -> None:
        self._app = app

    def _send(self, name: str, args: list[Any], task_id: str | None = None) -> None:
        self._app.send_task(name, args=args, queue=INGEST_QUEUE, task_id=task_id)

    def ingest(self, version_id: uuid.UUID, correlation_id: str) -> None:
        self._send(INGEST_TASK, [str(version_id), correlation_id])

    def purge_document(self, document_id: uuid.UUID) -> None:
        self._send(PURGE_DOCUMENT_TASK, [str(document_id)])

    def purge_knowledge_base(self, knowledge_base_id: uuid.UUID) -> None:
        self._send(PURGE_KNOWLEDGE_BASE_TASK, [str(knowledge_base_id)])

    def index_repository(self, version_id: uuid.UUID, correlation_id: str) -> None:
        self._send(INDEX_REPOSITORY_TASK, [str(version_id), correlation_id])

    def purge_repository(self, repository_id: uuid.UUID) -> None:
        self._send(PURGE_REPOSITORY_TASK, [str(repository_id)])

    def evaluate(self, run_id: uuid.UUID, correlation_id: str) -> None:
        self._send(EVALUATE_TASK, [str(run_id), correlation_id])
