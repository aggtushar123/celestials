from django.apps import AppConfig


class HealthConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "services.health"
    verbose_name = "Health rubrics"

    def ready(self):
        # Every filed interaction becomes a live health signal on save
        # (services/health/live.py). Connected here rather than with
        # @receiver so the list of models is in one place.
        from django.db.models.signals import post_delete, post_save

        from services.customers.models import Activity, Call, Email, SlackConversation, Ticket

        from . import live

        for model in (Email, Ticket, Call, Activity, SlackConversation):
            post_save.connect(
                live.on_saved, sender=model, dispatch_uid=f"live_health_save_{model.__name__}"
            )
            post_delete.connect(
                live.on_deleted, sender=model, dispatch_uid=f"live_health_delete_{model.__name__}"
            )
