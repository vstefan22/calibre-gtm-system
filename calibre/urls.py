from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import path

from gtm import views

urlpatterns = [
    path("", views.today, name="today"),
    path("pipeline/", views.pipeline, name="pipeline"),
    path("companies/<uuid:company_id>/", views.company_detail, name="company"),
    path("operations/", views.operations, name="operations"),
    path("work/<uuid:item_id>/<str:action>/", views.work_action, name="work-action"),
    path("login/", auth.LoginView.as_view(template_name="gtm/login.html"), name="login"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("admin/", admin.site.urls),
]
