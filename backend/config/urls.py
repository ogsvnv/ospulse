from django.contrib import admin
from django.urls import path
from monitor import views
urlpatterns=[path('admin/',admin.site.urls),path('api/hosts/',views.hosts),path('api/hosts/<int:pk>/',views.detail),path('api/ingest/',views.ingest)]
