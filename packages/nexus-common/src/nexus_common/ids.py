"""Time-ordered UUIDv7 identifiers (RFC 9562).

UUIDv7 keeps B-tree indexes compact because new keys are appended near the end of the index, while remaining
globally unique and non-guessable enough for identifiers (they are not secrets). Generation is monotonic
within a process: identifiers created in the same millisecond increase strictly.
"""

from __future__ import annotations

import os
import threading
import time
import uuid

_lock = threading.Lock()
_last_timestamp_ms = 0
_last_counter = 0
_COUNTER_BITS = 12
_COUNTER_MAX = (1 << _COUNTER_BITS) - 1


def uuid7() -> uuid.UUID:
    """Return a new UUIDv7: 48-bit Unix milliseconds, 12-bit monotonic counter, 62 random bits."""
    global _last_timestamp_ms, _last_counter  # noqa: PLW0603 - guarded by _lock
    with _lock:
        timestamp_ms = time.time_ns() // 1_000_000
        if timestamp_ms > _last_timestamp_ms:
            _last_timestamp_ms = timestamp_ms
            _last_counter = int.from_bytes(os.urandom(2)) & (_COUNTER_MAX >> 1)
        else:
            # Same millisecond (or clock moved backwards): keep ordering by incrementing the counter.
            _last_counter += 1
            if _last_counter > _COUNTER_MAX:
                _last_timestamp_ms += 1
                _last_counter = 0
            timestamp_ms = _last_timestamp_ms
        counter = _last_counter

    random_tail = int.from_bytes(os.urandom(8)) & ((1 << 62) - 1)
    value = (timestamp_ms & ((1 << 48) - 1)) << 80
    value |= 0x7 << 76  # version 7
    value |= counter << 64
    value |= 0b10 << 62  # RFC 9562 variant
    value |= random_tail
    return uuid.UUID(int=value)


def uuid7_timestamp_ms(value: uuid.UUID) -> int:
    """Extract the Unix millisecond timestamp embedded in a UUIDv7."""
    return value.int >> 80
