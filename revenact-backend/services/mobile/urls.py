from django.urls import path

from . import views

urlpatterns = [
    path("devices/", views.DeviceRegisterView.as_view(), name="mobile-devices"),
    path(
        "devices/unregister/",
        views.DeviceUnregisterView.as_view(),
        name="mobile-device-unregister",
    ),
    path("settings/", views.MobileSettingsView.as_view(), name="mobile-settings"),
    path("feed/", views.MobileFeedView.as_view(), name="mobile-feed"),
    path("decide/", views.MobileDecideView.as_view(), name="mobile-decide"),
    path("pairing/", views.PairingView.as_view(), name="mobile-pairing"),
    path("pairing/claim/", views.PairingClaimView.as_view(), name="mobile-pairing-claim"),
]
