from django.urls import path

from . import views

urlpatterns = [
    path("", views.A2aView.as_view(), name="a2a"),
    path("agent-card.json", views.AgentCardView.as_view(), name="a2a-card"),
]
