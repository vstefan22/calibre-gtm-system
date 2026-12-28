from django.urls import path
from .api import Intelligence

view = Intelligence.as_view()
urlpatterns = [
    path("intelligence/<str:section>/", view),
    path("intelligence/metrics/<str:code>/", view, {"section": "metrics"}),
    path("intelligence/metrics/<str:code>/records/", view, {"section": "records"}),
    path("issues/summary/", view, {"section": "summary"}),
    path("issues/<uuid:pk>/action/", view, {"section": "action"}),
    *[
        path(section + "/", view, {"section": section})
        for section in [
            "issues",
            "goals",
            "finance",
            "commitments",
            "agreements",
            "measurement-imports",
        ]
    ],
]
