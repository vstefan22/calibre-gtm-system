from django.urls import path

from .api import AttemptAPI, AudioAPI, DeskAPI, NextProspectAPI, OpenerAPI, WorkDialerAPI


ACTIONS = ("token", "simulate", "hangup", "reconcile", "outcome", "record", "stop-recording",
           "retry-media", "delete-media", "reviewed-empty")
urlpatterns = [
    path("", DeskAPI.as_view(), name="dialer-desk"),
    path("offers/<uuid:campaign_id>/opener/", OpenerAPI.as_view(), name="dialer-offer-opener"),
    path("campaigns/<uuid:campaign_id>/opener/", OpenerAPI.as_view(), name="dialer-opener"),
    path("attempts/<uuid:attempt_id>/next/", NextProspectAPI.as_view(), name="dialer-next-prospect"),
    path("work/<uuid:item_id>/", WorkDialerAPI.as_view(), name="dialer-work"),
    path("attempts/<uuid:attempt_id>/", AttemptAPI.as_view(), name="dialer-attempt"),
    path("attempts/<uuid:attempt_id>/audio/", AudioAPI.as_view(), name="dialer-audio"),
    *[path(f"attempts/<uuid:attempt_id>/{action}/", AttemptAPI.as_view(action=action), name=f"dialer-{action}")
      for action in ACTIONS],
]
