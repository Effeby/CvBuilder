from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from apps.catalog.preview import template_file_preview

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.accounts.pages_urls")),
    path("api/v1/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.catalog.urls")),
    path("api/v1/", include("apps.cvs.urls")),
    path("modeles/preview/<slug:slug>/", template_file_preview, name="template-file-preview"),
]

if settings.DEBUG:  # doc interactive et médias locaux : jamais en production
    urlpatterns += [
        path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
        path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    ]
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    urlpatterns += [
        re_path(
            r"^media/templates/thumbnails/(?P<path>.*)$",
            serve,
            {"document_root": settings.MEDIA_ROOT / "templates" / "thumbnails"},
        ),
    ]
