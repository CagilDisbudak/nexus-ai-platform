"""Execution jobs on RabbitMQ through Celery (ADR-0006, ADR-0023).

At-least-once delivery: messages are acknowledged after the run, a worker that dies returns its message to
the queue, and runs are claimed with a row lock and resumed from LangGraph checkpoints. The API publishes by
task name and never imports worker code.
"""

from __future__ import annotations

import uuid
from typing import Protocol

from celery import Celery
from kombu.entity import Exchange, Queue

from nexus_agents.config import Settings

EXECUTE_QUEUE = "agents.execute"
DEAD_LETTER_QUEUE = "agents.dead"
RUN_TASK = "nexus_agents.run_execution"


def create_celery(settings: Settings) -> Celery:
    broker = settings.broker_url.get_secret_value() if settings.broker_url else "memory://"
    app = Celery("nexus_agents", broker=broker)
    app.conf.update(
        task_queues=(
            Queue(
                EXECUTE_QUEUE,
                Exchange("agents", type="direct", durable=True),
                routing_key=EXECUTE_QUEUE,
                durable=True,
                queue_arguments={
                    "x-dead-letter-exchange": "agents.dlx",
                    "x-dead-letter-routing-key": DEAD_LETTER_QUEUE,
                },
            ),
            Queue(
                DEAD_LETTER_QUEUE,
                Exchange("agents.dlx", type="direct", durable=True),
                routing_key=DEAD_LETTER_QUEUE,
            ),
        ),
        task_default_queue=EXECUTE_QUEUE,
        task_routes={"nexus_agents.*": {"queue": EXECUTE_QUEUE, "routing_key": EXECUTE_QUEUE}},
        task_serializer="json",
        accept_content=["json"],
        task_ignore_result=True,
        result_backend=None,
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_time_limit=settings.max_timeout_seconds + 600,
        broker_connection_retry_on_startup=True,
        broker_transport_options={"confirm_publish": True},
        worker_hijack_root_logger=False,
        worker_send_task_events=False,
    )
    return app


class JobQueue(Protocol):
    def run(self, execution_id: uuid.UUID, correlation_id: str) -> None: ...


class CeleryJobQueue:
    def __init__(self, app: Celery) -> None:
        self._app = app

    def run(self, execution_id: uuid.UUID, correlation_id: str) -> None:
        self._app.send_task(RUN_TASK, args=[str(execution_id), correlation_id], queue=EXECUTE_QUEUE)
