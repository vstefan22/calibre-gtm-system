from django.contrib import admin

from .models import Company, Evidence, OfferAssignment, OutboxAction, Screening, SourceRun, Suppression


class AuditAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Company)
class CompanyAdmin(AuditAdmin):
    list_display = ("name", "domain", "country", "hq_verified")
    search_fields = ("name", "domain", "identity_key")


@admin.register(OfferAssignment)
class AssignmentAdmin(AuditAdmin):
    list_display = ("company", "offer", "reason", "created_at")
    list_filter = ("offer",)


@admin.register(OutboxAction)
class OutboxAdmin(AuditAdmin):
    list_display = ("key", "operation", "state", "attempts", "created_at")
    list_filter = ("operation", "state")


@admin.register(Screening)
class ScreeningAdmin(AuditAdmin):
    list_display = ("company", "version", "reason", "created_at")


@admin.register(Evidence)
class EvidenceAdmin(AuditAdmin):
    list_display = ("company", "source_run", "url", "observed_at")


@admin.register(Suppression)
class SuppressionAdmin(AuditAdmin):
    list_display = ("scope", "channel", "key", "reason")


@admin.register(SourceRun)
class SourceRunAdmin(AuditAdmin):
    list_display = ("key", "source", "row_count", "created_at")
