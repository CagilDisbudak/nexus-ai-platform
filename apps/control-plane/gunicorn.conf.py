"""Gunicorn configuration for the control plane container (values overridable via environment)."""

import os
import shutil
from pathlib import Path
from typing import Any

# Prometheus multiprocess mode: every worker writes its metrics to tmpfs; /metrics aggregates them (ADR-0040).
METRICS_DIR = os.environ.setdefault("PROMETHEUS_MULTIPROC_DIR", "/dev/shm/nexus-metrics")  # noqa: S108

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
worker_class = "gthread"
workers = int(os.environ.get("GUNICORN_WORKERS", "2"))
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
graceful_timeout = 25  # below Docker's default 30 s stop timeout so in-flight requests finish
keep_alive = 5
max_requests = 2000
max_requests_jitter = 200
worker_tmp_dir = "/dev/shm"  # noqa: S108 - heartbeat files on tmpfs, not on the read-only image
accesslog = None  # requests are logged by AccessLogMiddleware as structured JSON
errorlog = "-"
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "127.0.0.1")
limit_request_line = 8190
limit_request_fields = 100
# Gunicorn 27 opens a control socket under $HOME by default; the container user has no home.
control_socket_disable = True


def on_starting(_server: Any) -> None:
    shutil.rmtree(METRICS_DIR, ignore_errors=True)
    Path(METRICS_DIR).mkdir(parents=True, exist_ok=True)


def child_exit(_server: Any, worker: Any) -> None:
    from prometheus_client import multiprocess

    multiprocess.mark_process_dead(worker.pid)


def post_fork(_server: Any, _worker: Any) -> None:
    """Tracing per worker process (the batch exporter's thread does not survive a fork)."""
    from nexus_control.telemetry import setup_tracing

    setup_tracing()
