"""Train each tenant's churn model in BigQuery ML and bring its scores home.

Per organisation, never pooled: a tenant's predictions come only from its own
customers' history. A tenant without enough labelled churn (sql.MIN_*_ROWS)
gets no model and no predictions, and any it had are removed, so the screen
falls back to the stated-assumption estimate instead of showing a number
nobody could defend.
"""

import json
import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import transaction

from services.accounts.models import Organisation
from services.customers.models import Customer

from . import sql
from .models import ChurnPrediction

logger = logging.getLogger(__name__)


@dataclass
class OrgResult:
    organisation_id: int
    trained: bool
    scored: int = 0
    reason: str = ""


def run(client, dataset, organisations=None):
    client.query(sql.render(sql.CHURN_FEATURES_VIEW, dataset))
    orgs = organisations if organisations is not None else Organisation.objects.all()
    return [_run_one(client, dataset, org) for org in orgs]


def _run_one(client, dataset, org):
    counts = client.query(sql.render(sql.TRAINING_COUNTS, dataset), {"org": org.id})[0]
    churned = int(counts["churned_rows"] or 0)
    retained = int(counts["retained_rows"] or 0)
    if churned < sql.MIN_CHURNED_ROWS or retained < sql.MIN_RETAINED_ROWS:
        ChurnPrediction.objects.filter(organisation=org).delete()
        return OrgResult(
            org.id,
            trained=False,
            reason=f"not enough history ({churned} churned, {retained} retained rows)",
        )

    client.query(sql.render(sql.TRAIN, dataset, org.id), {"org": org.id})
    evaluation = client.query(sql.render(sql.EVALUATE, dataset, org.id))
    roc_auc = evaluation[0]["roc_auc"] if evaluation else None
    rows = client.query(sql.render(sql.PREDICT, dataset, org.id), {"org": org.id})
    scored = save(
        org, rows, roc_auc=roc_auc, training_rows=churned + retained, churned_rows=churned
    )
    return OrgResult(org.id, trained=True, scored=scored)


def save(org, rows, *, roc_auc, training_rows, churned_rows):
    """Replace `org`'s predictions with `rows`. Rows for a customer that is
    not this tenant's, or no longer exists, are dropped here rather than
    trusted: the warehouse is a copy, and copies go stale."""

    own = set(Customer.objects.filter(organisation=org).values_list("id", flat=True))
    auc = _decimal(roc_auc)
    keep = []
    with transaction.atomic():
        for row in rows:
            customer_id = int(row["customer_id"])
            if customer_id not in own or row["probability"] is None:
                continue
            ChurnPrediction.objects.update_or_create(
                customer_id=customer_id,
                defaults={
                    "organisation": org,
                    "probability": _decimal(row["probability"]),
                    "drivers": parse_drivers(row["drivers"]),
                    "as_of": date.fromisoformat(row["as_of"]),
                    "model_roc_auc": auc,
                    "training_rows": training_rows,
                    "churned_rows": churned_rows,
                },
            )
            keep.append(customer_id)
        ChurnPrediction.objects.filter(organisation=org).exclude(customer_id__in=keep).delete()
    return len(keep)


def parse_drivers(raw):
    """BigQuery's top_feature_attributions, as [{"feature", "attribution"}],
    keeping only features this app knows how to name."""

    if not raw:
        return []
    drivers = []
    for item in json.loads(raw):
        if item.get("feature") in sql.FEATURES:
            drivers.append(
                {"feature": item["feature"], "attribution": round(float(item["attribution"]), 4)}
            )
    return drivers


def _decimal(value):
    if value is None:
        return None
    return Decimal(str(value)).quantize(Decimal("0.0001"))
