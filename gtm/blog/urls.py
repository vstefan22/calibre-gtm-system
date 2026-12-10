from django.urls import path

from . import api

urlpatterns = [
    path("", api.QueueAPI.as_view()),
    path("settings/", api.SettingsAPI.as_view()),
    path("topics/", api.TopicsAPI.as_view()),
    path("linkedin/", api.LinkedInAPI.as_view()),
    path("sources/", api.SourcesAPI.as_view()),
    path("sources/<uuid:source_id>/linkedin/", api.ShareAPI.as_view()),
    path("articles/<uuid:article_id>/linkedin/", api.ShareAPI.as_view()),
    path("sources/<uuid:source_id>/file/", api.AssetAPI.as_view()),
    path("runs/<uuid:run_id>/", api.RunAPI.as_view()),
    path("exports/<uuid:export_id>/file/", api.ExportAPI.as_view()),
    path("publications/<uuid:publication_id>/measurements/", api.MeasurementAPI.as_view()),
    path("articles/<uuid:article_id>/", api.ArticleAPI.as_view()),
    *[path(f"articles/<uuid:article_id>/{action}/", api.ArticleActionAPI.as_view(action=action))
      for action in ("draft", "edit", "approval", "feedback", "export", "publication")],
]
