from django.apps import AppConfig


class WarehouseConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "services.warehouse"
    verbose_name = "Warehouse (BigQuery)"
