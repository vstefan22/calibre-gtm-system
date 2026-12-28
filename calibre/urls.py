from django.contrib import admin
from django.urls import include, path

from gtm import api
from gtm.dialer import api as dialer_api
from gtm.frontend import workspace_shell
from gtm.rescue import api as rescue_api
from gtm.saas import api as saas_api

from gtm.styles import StyleAPI

urlpatterns = [
    path("api/drupal/", include("gtm.drupal.api")),
    path("screening/drupal/", workspace_shell, name="drupal-screening"),
    path("api/blog/styles/", StyleAPI.as_view(), {"channel": "blog"}),
    path("api/linkedin/styles/", StyleAPI.as_view(), {"channel": "linkedin"}),
    path("api/dialer/", include("gtm.dialer.urls")),
    path("twilio/voice/", dialer_api.voice_webhook, name="twilio-voice"),
    path("twilio/progress/<uuid:attempt_id>/", dialer_api.progress_webhook, name="twilio-progress"),
    path("twilio/recording/<uuid:attempt_id>/", dialer_api.recording_webhook, name="twilio-recording"),
    path("api/crm/", include("gtm.crm.urls")),
    path("api/networking/", include("gtm.networking.urls")),
    path("networking/", workspace_shell, name="networking"),
    path("api/blog/", include("gtm.blog.urls")),
    path("blog/", workspace_shell, name="blog"),
    path("blog/<uuid:article_id>/", workspace_shell, name="blog-article"),
    path("api/linkedin/", include("gtm.linkedin.urls")),
    path("linkedin/", workspace_shell, name="linkedin"),
    path("crm/<str:section>/", workspace_shell, name="crm-tab"),
    path("crm/", workspace_shell, name="crm"),
    path("api/session/", api.SessionAPI.as_view(), name="api-session"),
    path("api/rescue/", rescue_api.QueueAPI.as_view(), name="api-rescue"),
    path("api/rescue/<uuid:candidate_id>/", rescue_api.EvidenceAPI.as_view(), name="api-rescue-evidence"),
    path("api/saas-intake/ownership/", include("gtm.saas.ownership.api")),
    path("screening/ownership/", workspace_shell, name="ownership-review"),
    path("api/saas-intake/", saas_api.IntakeAPI.as_view(), name="api-saas-intake"),
    path("api/saas-intake/manual-review/", saas_api.ManualReviewAPI.as_view(), name="api-saas-manual-review"),
    path("api/saas-intake/manual-review/<uuid:route_id>/decision/", saas_api.ManualReviewDecisionAPI.as_view(),
         name="api-saas-manual-decision"),
    path("screening/manual-review/", workspace_shell, name="saas-manual-review"),
    path("api/saas-intake/screening/", saas_api.ScreeningLogAPI.as_view(), name="api-saas-screening"),
    path("api/saas-intake/exclusions/", saas_api.ScreeningLogAPI.as_view(excluded=True), name="api-saas-exclusions"),
    path("api/saas-intake/candidates/", saas_api.ApolloCandidatesAPI.as_view(), name="api-saas-candidates"),
    path("api/saas-intake/candidates/<uuid:candidate_id>/", saas_api.ApolloCandidatesAPI.as_view(),
         name="api-saas-candidate"),
    path("api/saas-intake/decisions/<uuid:entry_id>/review/",saas_api.EvidenceAPI.as_view()),
    path("api/saas-intake/synchronization/<uuid:entry_id>/reconcile/",saas_api.ReconcileAPI.as_view()),
    path("api/saas-intake/companies/<uuid:entry_id>/timeline/",saas_api.LedgerAPI.as_view(),{"section":"companies"}),
    path("api/saas-intake/<slug:section>/",saas_api.LedgerAPI.as_view()),
    path("api/saas-intake/<slug:section>/<uuid:entry_id>/",saas_api.LedgerAPI.as_view()),
    path("screening/apollo-candidates/", workspace_shell, name="saas-candidates"),
    path("screening/results/", workspace_shell, name="saas-screening"),
    path("screening/excluded/", workspace_shell, name="saas-exclusions"),
    path("api/screening/", api.ScreeningAPI.as_view(), name="api-screening"),
    path("screening/", workspace_shell, name="screening"),
    path("api/today/", api.TodayAPI.as_view(), name="api-today"),
    path("api/settings/", api.WorkspaceSettingsAPI.as_view(), name="api-settings"),
    path("api/companies/<uuid:company_id>/", api.CompanyAPI.as_view(), name="api-company"),
    path("api/operations/", api.OperationsAPI.as_view(), name="api-operations"),
    path("api/work/<uuid:item_id>/", api.WorkDetailAPI.as_view(), name="api-work"),
    path("api/work/<uuid:item_id>/start/", api.WorkActionAPI.as_view(action="start"), name="api-work-start"),
    path("api/work/<uuid:item_id>/outcome/", api.WorkActionAPI.as_view(action="outcome"), name="api-work-outcome"),
    path("", workspace_shell, name="today"),
    path("companies/<uuid:company_id>/", workspace_shell, name="company"),
    path("operations/", workspace_shell, name="operations"),
    path("settings/", workspace_shell, name="workspace-settings"),
    path("login/", workspace_shell, name="login"),
    path("admin/", admin.site.urls),
]
