from django.contrib import admin
from .models import Host
@admin.register(Host)
class HostAdmin(admin.ModelAdmin):
    list_display=['name','last_seen','token_active','token_created_at']
    readonly_fields=['name','last_seen','latest','token_active','token_created_at']
    def has_add_permission(self,request): return False
