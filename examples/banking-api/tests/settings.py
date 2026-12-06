"""Settings for the automated test suite.

Tests use an in-memory SQLite database and a throwaway signing key, so they never write a
database file and never need a real secret.
"""

import os

os.environ.setdefault("BANKAPI_SECRET_KEY", "test-suite-signing-key-not-a-real-secret")

from bankapi.settings import *  # noqa: F403

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
