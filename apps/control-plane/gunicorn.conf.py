"""Gunicorn configuration for the control plane container (values overridable via environment)."""

import os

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
