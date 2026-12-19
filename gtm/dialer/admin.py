from django.contrib import admin

from .models import ApolloBinding, CallScript


@admin.register(CallScript)
class CallScriptAdmin(admin.ModelAdmin):
    list_display = ("offer", "scope", "version", "enabled")
    list_filter = ("scope", "enabled")
    list_select_related = ("campaign",)

    @admin.display(description="Offer", ordering="campaign__name")
    def offer(self, script):
        return script.campaign

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "campaign":
            kwargs["label"] = "Offer"
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


@admin.register(ApolloBinding)
class ApolloBindingAdmin(admin.ModelAdmin):
    list_display = ("work", "tenant", "task_id", "verified_at")
    raw_id_fields = ("work",)
