"""Gunicorn settings, picked up automatically by `gunicorn wsgi:application`.

Threads let one small instance serve several people at once: most of a request's
time is spent waiting for the database, not using the CPU. Override any value
with environment variables (WEB_CONCURRENCY, GUNICORN_THREADS) without a code change.
"""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
workers = int(os.environ.get("WEB_CONCURRENCY", "2"))
worker_class = "gthread"
threads = int(os.environ.get("GUNICORN_THREADS", "4"))
timeout = 60                 # photo uploads on slow connections
keepalive = 5                # reuse browser connections between page and its assets
preload_app = False          # each worker opens its own database pool
accesslog = "-"
