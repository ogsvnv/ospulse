from django.urls import path
from . import views

urlpatterns = [
    path('',views.sites), path('inventory/',views.inventory), path('log/',views.journal),
    path('<int:pk>/',views.site_detail), path('<int:pk>/run/',views.run_now),
    path('agent/<str:action>/',views.agent),
]
