from django.urls import path

from . import views

urlpatterns = [
    path("<int:customer_id>/", views.ChurnPredictionView.as_view(), name="churn-prediction"),
]
