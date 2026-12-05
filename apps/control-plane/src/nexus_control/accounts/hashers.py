"""Password hashing parameters."""

from __future__ import annotations

from django.contrib.auth.hashers import Argon2PasswordHasher


class NexusArgon2PasswordHasher(Argon2PasswordHasher):
    """Argon2id with the OWASP Password Storage Cheat Sheet baseline (m=19 MiB, t=2, p=1).

    Django's defaults (m=100 MiB, p=8) multiply memory per concurrent login, which can exhaust small
    containers; the OWASP parameters keep strong resistance with bounded memory.
    """

    time_cost = 2
    memory_cost = 19_456
    parallelism = 1
