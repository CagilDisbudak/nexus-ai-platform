from django.apps import AppConfig


class EventsConfig(AppConfig):
    name = "nexus_control.events"
    label = "events"
    verbose_name = "Domain events (transactional outbox)"
