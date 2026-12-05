from django.apps import AppConfig
from django.db.models.signals import post_migrate


class IamConfig(AppConfig):
    name = "nexus_control.iam"
    label = "iam"
    verbose_name = "Identity and access management"

    def ready(self) -> None:
        from nexus_control.iam.sync import on_post_migrate

        post_migrate.connect(on_post_migrate, dispatch_uid="nexus_iam_sync_catalog")
