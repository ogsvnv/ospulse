from django.contrib import admin
from django.urls import include, path
from monitor import views, token_views, auth_views, alert_views, command_views
urlpatterns=[path("api/sites/",include("monitor.websites.urls")),path('admin/',admin.site.urls),path('api/hosts/',views.hosts),path('api/dockers/',views.dockers),path('api/postgres-stats/',views.postgres_stats),path('api/hosts/<int:pk>/',views.detail),path('api/ingest/',views.ingest),path('api/ingest/buffered/',views.buffered_ingest),path('api/hosts/<int:pk>/commands/',command_views.host_commands),path('api/agent/commands/<uuid:command_id>/result/',command_views.command_result),path('api/agent-updates/',command_views.agent_updates),path('api/agent-updates/<uuid:batch_id>/',command_views.agent_update_detail),path('api/logs/',command_views.logs),
    path('api/hosts/<int:pk>/history/',views.host_history),
    path('api/hosts/<int:pk>/availability/',views.availability),
    path('api/auth/session/',auth_views.session),
    path('api/auth/login/',auth_views.sign_in),
    path('api/auth/logout/',auth_views.sign_out),
    path('api/api-tokens/access/',token_views.capability),
    path('api/api-tokens/',token_views.tokens),
    path('api/api-tokens/<int:pk>/<str:action>/',token_views.token_action),
    path('api/alerts/config/',alert_views.configuration),
    path('api/alerts/problems/',alert_views.problems),
    path('api/alerts/problems/<int:pk>/acknowledge/',alert_views.acknowledge),
    path('api/alerts/notifications/',alert_views.notifications),
    path('api/alerts/test/',alert_views.test_notification),
]
