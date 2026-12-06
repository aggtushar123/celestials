from django.urls import path

from . import views

urlpatterns = [path("", views.VoiceStatusView.as_view(), name="voice-status")]
