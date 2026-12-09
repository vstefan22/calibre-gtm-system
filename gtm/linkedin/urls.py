from django.urls import path

from . import api

urlpatterns = [
    path("chatgpt/", api.ChatGPTAPI.as_view(), name="linkedin-chatgpt"),
    path("chatgpt/callback/", api.chatgpt_callback, name="linkedin-chatgpt-callback"),
    path("week/", api.WeekAPI.as_view(), name="linkedin-week"),
    path("week/<str:monday>/direction/", api.DirectionAPI.as_view(), name="linkedin-direction"),
    path("slots/<uuid:pk>/", api.SlotAPI.as_view(), name="linkedin-slot"),
    path("slots/<uuid:pk>/drafts/", api.DraftAPI.as_view(), name="linkedin-draft"),
    path("voices/", api.VoiceAPI.as_view(), name="linkedin-voices"),
    path("voices/<uuid:pk>/", api.VoiceAPI.as_view(), name="linkedin-voice"),
    path("voices/<uuid:pk>/preferences/", api.PreferenceAPI.as_view(), name="linkedin-preference"),
    path("materials/", api.MaterialsAPI.as_view(), name="linkedin-materials"),
    path("materials/<uuid:pk>/file/", api.AssetAPI.as_view(), name="linkedin-asset"),
    path("cutoff/", api.CutoffAPI.as_view(), name="linkedin-cutoff"),
]
