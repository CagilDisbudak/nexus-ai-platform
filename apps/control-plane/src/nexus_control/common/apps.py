from django.apps import AppConfig


class CommonConfig(AppConfig):
    name = "nexus_control.common"
    label = "common"
    verbose_name = "Common"

    def ready(self) -> None:
        # Registers the OpenAPI extensions for the custom authentication classes.
        from nexus_control.common import openapi  # noqa: F401
