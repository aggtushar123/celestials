from django.contrib import admin

from .models import ChurnPrediction


@admin.register(ChurnPrediction)
class ChurnPredictionAdmin(admin.ModelAdmin):
    list_display = ("customer", "organisation", "probability", "model_roc_auc", "scored_at")
    list_filter = ("organisation",)
    readonly_fields = [f.name for f in ChurnPrediction._meta.fields]
