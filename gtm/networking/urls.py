from django.urls import path

from . import api


urlpatterns = [
    path("settings/", api.SettingsAPI.as_view()),
    path("travel/", api.TravelAPI.as_view()),
    path("travel/<int:period_id>/", api.TravelAPI.as_view()),
    path("week/", api.WeekAPI.as_view()),
    path("refresh/", api.RefreshAPI.as_view()),
    path("runs/<uuid:run_id>/", api.RunAPI.as_view()),
]
