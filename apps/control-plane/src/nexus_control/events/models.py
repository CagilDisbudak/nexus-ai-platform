"""Transactional outbox of domain events (DIST-002, DIST-003, ADR-0037).

A row is written in the same transaction as the state change it describes and published to Kafka by the relay
(`manage.py relay_domain_events`) at least once; consumers deduplicate by `event_id`.
"""

from __future__ import annotations

from django.db import models

from nexus_control.common.models import UUIDModel


class DomainEvent(UUIDModel):
    """`id` is the event ID of the envelope; `envelope` is exactly what is published."""

    topic = models.CharField(max_length=200)
    key = models.CharField(max_length=200)
    event_type = models.CharField(max_length=100)
    envelope = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)
    next_attempt_at = models.DateTimeField(auto_now_add=True)
    attempts = models.PositiveIntegerField(default=0)
    last_error = models.CharField(max_length=500, blank=True, default="")
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["next_attempt_at"],
                name="domain_events_pending",
                condition=models.Q(published_at__isnull=True),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} {self.id}"
