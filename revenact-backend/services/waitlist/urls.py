from django.urls import path

from . import views

urlpatterns = [
    path("", views.WaitlistJoinView.as_view(), name="waitlist-join"),
    path("ask/", views.WaitlistAskView.as_view(), name="waitlist-ask"),
    path("<str:token>/feedback/", views.WaitlistFeedbackView.as_view(), name="waitlist-feedback"),
]
