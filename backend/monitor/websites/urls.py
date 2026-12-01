from .dashboard import dashboard, preferences
from django.urls import path
from . import views, admin_views as ops

urlpatterns = [
    path("dashboard/", dashboard),
    path("preferences/", preferences),
    path("", views.sites),
    path("inventory/", views.inventory),
    path("log/", views.journal),
    path("<int:pk>/", views.site_detail),
    path("<int:pk>/run/", views.run_now),
    path("overview/", ops.overview),
    path("settings/", ops.settings_view),
    path("public/", ops.public_status),
    path("windows/", ops.windows),
    path("windows/<int:pk>/stop/", ops.stop_window),
    path("incidents/", ops.incidents),
    path("<int:pk>/dependencies/", ops.dependency_view),
    path("agent/<str:action>/", views.agent),
]
