from django.contrib import admin
from .models import Host
@admin.register(Host)
class HostAdmin(admin.ModelAdmin):
    list_display=['name','last_seen']
    readonly_fields=['name','last_seen','latest']
    def has_add_permission(self,request): return False
