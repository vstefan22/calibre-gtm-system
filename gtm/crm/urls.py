from django.urls import path

from . import api, variants

urlpatterns = [
    path("variants/", variants.VariantsAPI.as_view(), name="crm-variants"),
    path("prospects/<uuid:pk>/variant/", variants.VariantAssignmentAPI.as_view(), name="crm-variant-assignment"),
    path("catalog/", api.CatalogAPI.as_view(), name="crm-catalog"),
    path("offers/", api.CampaignsAPI.as_view(), name="crm-offers"),
    path("offers/<uuid:pk>/", api.CampaignAPI.as_view(), name="crm-offer"),
    path("campaigns/", api.CampaignsAPI.as_view(), name="crm-campaigns"),
    path("campaigns/<uuid:pk>/", api.CampaignAPI.as_view(), name="crm-campaign"),
    path("prospects/", api.ProspectsAPI.as_view(), name="crm-prospects"),
    path("prospects/<uuid:pk>/", api.ProspectAPI.as_view(), name="crm-prospect"),
    path("prospects/<uuid:pk>/action/", api.ProspectActionAPI.as_view()),
    path("prospects/<uuid:pk>/personalization/", api.PersonalizationAPI.as_view()),
    path("initialize/", api.InitializeBatchAPI.as_view()),
    path("ai-review/", api.AIReviewAPI.as_view()),
    path("activity/", api.ActivitiesAPI.as_view(), name="crm-activity"),
    path("activity/<uuid:pk>/amend/", api.AmendActivityAPI.as_view()),
    path("opportunities/", api.DealsAPI.as_view(), name="crm-opportunities"),
    path("opportunities/<uuid:pk>/", api.DealAPI.as_view()),
    path("opportunities/<uuid:pk>/action/", api.DealActionAPI.as_view()),
    path("experiments/", api.ExperimentsAPI.as_view(), name="crm-experiments"),
    path("experiments/<uuid:pk>/", api.ExperimentAPI.as_view()),
    path("metrics/", api.MetricsAPI.as_view(), name="crm-metrics"),
    path("import/", api.ImportAPI.as_view(), name="crm-import"),
    path("import/source/<uuid:pk>/", api.ImportSourceAPI.as_view()),
    path("apollo/import/", api.ApolloImportAPI.as_view()),
    path("apollo/personalization/", api.PersonalizationSyncAPI.as_view()),
    path("apollo/receipt/", api.ReceiptAPI.as_view()),
]
