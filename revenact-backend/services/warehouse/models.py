from django.db import models


class ChurnPrediction(models.Model):
    """The churn model's latest reading for one organization.

    Written by `sync_warehouse` from that tenant's own BigQuery ML model
    (services/warehouse/churn.py), replaced each night, and removed when the
    organization churns or the tenant's model can no longer be trained. One
    row per organization: the history lives in BigQuery, not here.

    Sits beside `services.customers.churn`, the stated-assumption estimate,
    rather than replacing it: that one works from day one; this one only
    exists once a tenant has enough churn history to learn from.
    """

    organisation = models.ForeignKey(
        "accounts.Organisation", related_name="churn_predictions", on_delete=models.CASCADE
    )
    customer = models.OneToOneField(
        "customers.Customer", related_name="churn_prediction", on_delete=models.CASCADE
    )
    probability = models.DecimalField(
        max_digits=5, decimal_places=4, help_text="0-1: chance of churning within 90 days."
    )
    drivers = models.JSONField(
        default=list,
        help_text='The top features behind this reading: [{"feature", "attribution"}].',
    )
    as_of = models.DateField(help_text="The snapshot the features were read from.")
    model_roc_auc = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="The tenant model's ROC AUC on its held-out rows, when measurable.",
    )
    training_rows = models.PositiveIntegerField()
    churned_rows = models.PositiveIntegerField()
    scored_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.customer_id}: {self.probability}"


class ExportWatermark(models.Model):
    """How far one warehouse table has been exported (spec LH-11), so a night
    sends only what is new instead of everything again. `day` for the
    date-partitioned tables, `last_id` for the append-only ones."""

    table = models.CharField(max_length=64, unique=True)
    day = models.DateField(null=True, blank=True)
    last_id = models.BigIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.table}: {self.day or self.last_id}"
