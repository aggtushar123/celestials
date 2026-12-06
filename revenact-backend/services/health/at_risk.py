"""The At risk list: the records most likely to churn, and why (spec LH-9).

One number per record with where it came from:

- **`model`**: the tenant's own churn model (`warehouse.ChurnPrediction`),
  when the tenant has enough churn history for one and the nightly run has
  scored the record. Organizations only: no model is trained on Accounts.
- **`estimate`**: the stated-assumption rule (`customers.churn.risk_of_loss`)
  otherwise. Always available, and never presented as a prediction.

Refreshed nightly with the scores it reads. A record is on the list at or
above `threshold`; the list is ranked, most at risk first, and names only
records the caller may open (the rest are simply not theirs to see, so they
are not counted either).
"""

from services.customers.churn import risk_of_loss
from services.customers.models import Customer, with_account_health_inputs, with_health_inputs
from services.customers.scoping import live_customers, visible_accounts

from . import catalogue

DEFAULT_THRESHOLD = 0.25
DEFAULT_LIMIT = 25
MAX_LIMIT = 100
DRIVERS = 3


def _owner(record):
    owner = record.owner
    return None if owner is None else {"id": owner.pk, "name": owner.name}


def _estimate(record, today):
    days = record.health_inputs(today=today, needs={"days_since_touch"})["days_since_touch"]
    risk, factors = risk_of_loss(record, days_since_touch=days)
    ranked = sorted(factors, key=lambda factor: -factor["points"])[:DRIVERS]
    return risk, [{"label": f["label"], "weight": f["points"]} for f in ranked]


def _from_model(prediction):
    from services.warehouse.sql import FEATURES

    drivers = [
        {"label": FEATURES[d["feature"]], "weight": d["attribution"]}
        for d in prediction.drivers
        if d.get("feature") in FEATURES
    ]
    return float(prediction.probability), drivers[:DRIVERS]


def build(user, record_type, *, today, threshold=DEFAULT_THRESHOLD, limit=DEFAULT_LIMIT):
    """The payload for `GET /health/at-risk/`."""
    predictions = {}
    if record_type == catalogue.ACCOUNT:
        # SOC2:AUTH-02 only accounts the caller may open
        records = with_account_health_inputs(
            visible_accounts(user).exclude(lifecycle_stage=Customer.LifecycleStage.CHURN),
            needs={"days_since_touch"},
        ).select_related("owner")
    else:
        from services.warehouse.models import ChurnPrediction

        # SOC2:AUTH-02 only organizations the caller may open
        records = with_health_inputs(
            live_customers(user).exclude(lifecycle_stage=Customer.LifecycleStage.CHURN),
            needs={"days_since_touch"},
        ).select_related("owner")
        predictions = {
            p.customer_id: p
            for p in ChurnPrediction.objects.filter(organisation_id=user.organisation_id)
        }

    rows = []
    for record in records:
        prediction = predictions.get(record.pk)
        if prediction is not None:
            probability, drivers = _from_model(prediction)
            source = "model"
        else:
            probability, drivers = _estimate(record, today)
            source = "estimate"
        if probability < threshold:
            continue
        rows.append(
            {
                "id": record.pk,
                "name": record.name,
                "probability": round(probability, 4),
                "source": source,
                "drivers": drivers,
                "health_score": str(record.health_score),
                "health_category": str(record.health_category),
                "renewal_date": record.renewal_date.isoformat() if record.renewal_date else None,
                "owner": _owner(record),
            }
        )
    rows.sort(key=lambda row: (-row["probability"], row["name"].casefold(), row["id"]))
    return {
        "applies_to": record_type,
        "threshold": threshold,
        "count": len(rows),
        "results": rows[:limit],
    }
