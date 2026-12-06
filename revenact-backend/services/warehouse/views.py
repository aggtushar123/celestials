from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from services.customers.scoping import get_visible_customer

from .models import ChurnPrediction
from .sql import FEATURES


def payload(prediction):
    if prediction is None:
        return None
    return {
        "probability": float(prediction.probability),
        "as_of": prediction.as_of.isoformat(),
        "scored_at": prediction.scored_at.isoformat(),
        "drivers": [
            {
                "feature": d["feature"],
                "label": FEATURES[d["feature"]],
                "attribution": d["attribution"],
            }
            for d in prediction.drivers
            if d.get("feature") in FEATURES
        ],
        "model": {
            "roc_auc": float(prediction.model_roc_auc)
            if prediction.model_roc_auc is not None
            else None,
            "training_rows": prediction.training_rows,
            "churned_rows": prediction.churned_rows,
        },
    }


class ChurnPredictionView(APIView):
    """GET /api/v1/churn-predictions/<customer_id>/ — the tenant model's latest
    reading for one organization the caller may open (404 otherwise).

    `prediction` is null when there is none: the tenant has too little churn
    history for a model, or the nightly run has not scored this organization
    yet. The screen then shows the stated-assumption estimate alone."""

    permission_classes = [IsAuthenticated]

    def get(self, request, customer_id):
        customer = get_visible_customer(request, customer_id)  # SOC2:AUTH-02
        prediction = ChurnPrediction.objects.filter(customer=customer).first()
        return Response({"customer_id": customer.id, "prediction": payload(prediction)})
