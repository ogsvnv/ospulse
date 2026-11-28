from django.contrib import admin
from django.urls import path
from monitor import views, token_views
urlpatterns=[path('admin/',admin.site.urls),path('api/hosts/',views.hosts),path('api/hosts/<int:pk>/',views.detail),path('api/ingest/',views.ingest),
    path('api/api-tokens/access/',token_views.capability),
    path('api/api-tokens/',token_views.tokens),
    path('api/api-tokens/<int:pk>/<str:action>/',token_views.token_action),
]
