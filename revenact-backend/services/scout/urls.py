from django.urls import path

from . import views

urlpatterns = [
    path("", views.ScoutView.as_view(), name="scout"),
    path("agent-card.json", views.AgentCardView.as_view(), name="scout-card"),
]
