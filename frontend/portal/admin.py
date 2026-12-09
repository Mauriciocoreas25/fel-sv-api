from django.contrib import admin

from portal.models import UserTenantProfile


@admin.register(UserTenantProfile)
class UserTenantProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "role", "tenant_name", "tenant_id", "updated_at")
    list_filter = ("role",)
    search_fields = ("user__username", "user__email", "tenant_name")
