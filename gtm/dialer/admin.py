from django.contrib import admin

from .models import ApolloBinding, CallScript


@admin.register(CallScript)
class CallScriptAdmin(admin.ModelAdmin):
    list_display = ("campaign", "scope", "version", "enabled")
    list_filter = ("scope", "enabled")


@admin.register(ApolloBinding)
class ApolloBindingAdmin(admin.ModelAdmin):
    list_display = ("work", "tenant", "task_id", "verified_at")
    raw_id_fields = ("work",)
