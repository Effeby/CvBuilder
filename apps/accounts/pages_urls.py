from django.urls import path
from django.views.generic import TemplateView

urlpatterns = [
    path("", TemplateView.as_view(template_name="accounts/home.html"), name="home-page"),
    path("inscription/", TemplateView.as_view(template_name="accounts/register.html"), name="register-page"),
    path("connexion/", TemplateView.as_view(template_name="accounts/login.html"), name="login-page"),
    path(
        "mot-de-passe-oublie/",
        TemplateView.as_view(template_name="accounts/password_reset.html"),
        name="password-reset-page",
    ),
    path("verification/", TemplateView.as_view(template_name="accounts/verify_email.html"), name="verify-page"),
    path("modeles/", TemplateView.as_view(template_name="accounts/templates.html"), name="templates-page"),
    path("cv/<uuid:cv_id>/", TemplateView.as_view(template_name="accounts/editor.html"), name="cv-editor-page"),
]
