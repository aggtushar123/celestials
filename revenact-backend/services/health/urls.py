from django.urls import path

from . import views

urlpatterns = [
    path("catalogue/", views.CatalogueView.as_view(), name="health-catalogue"),
    path("at-risk/", views.AtRiskView.as_view(), name="health-at-risk"),
    path("rubrics/", views.RubricListCreateView.as_view(), name="health-rubric-list"),
    path("rubrics/<int:pk>/", views.RubricDetailView.as_view(), name="health-rubric-detail"),
    path(
        "rubrics/<int:pk>/components/",
        views.RubricComponentsView.as_view(),
        name="health-rubric-components",
    ),
    path(
        "rubrics/<int:pk>/preview/",
        views.RubricPreviewView.as_view(),
        name="health-rubric-preview",
    ),
    path(
        "rubrics/<int:pk>/publish/",
        views.RubricPublishView.as_view(),
        name="health-rubric-publish",
    ),
    path(
        "rubrics/<int:pk>/versions/",
        views.RubricVersionsView.as_view(),
        name="health-rubric-versions",
    ),
]
