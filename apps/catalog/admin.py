from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import path, reverse
from django.utils.html import format_html

from apps.rendering.engine import RenderError
from apps.rendering.pdf import PdfError, render_cv_pdf
from apps.rendering.sample import render_sample_html, render_sample_cv

from .models import Template, TemplateVersion

PREVIEW_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"


class TemplateVersionInline(admin.StackedInline):
    model = TemplateVersion
    extra = 0
    fields = (
        "version",
        "html_source",
        "css_source",
        "settings_schema",
        "default_settings",
        "published_at",
        "preview_links",
    )
    readonly_fields = ("preview_links",)

    @admin.display(description="Aperçu")
    def preview_links(self, obj):
        if not obj.pk:
            return "Enregistrez d’abord cette version."
        url = reverse("admin:catalog_templateversion_preview", args=[obj.pk])
        return format_html(
            '<a href="{0}" target="_blank" rel="noopener">Aperçu HTML</a> · '
            '<a href="{0}?pdf=1" target="_blank" rel="noopener">PDF d’exemple</a>',
            url,
        )


@admin.register(Template)
class TemplateAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "status", "sort_order")
    list_filter = ("status", "category")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [TemplateVersionInline]

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(TemplateVersion)
class TemplateVersionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "published_at")

    def get_urls(self):
        custom = [
            path(
                "<int:object_id>/preview/",
                self.admin_site.admin_view(self.preview_view),
                name="catalog_templateversion_preview",
            )
        ]
        return custom + super().get_urls()

    def preview_view(self, request, object_id):
        if not self.has_view_permission(request):
            raise PermissionDenied
        version = get_object_or_404(TemplateVersion, pk=object_id)
        language = "en" if request.GET.get("lang") == "en" else "fr"
        try:
            if request.GET.get("pdf"):
                content = render_cv_pdf(render_sample_cv(version, language))
                response = HttpResponse(content, content_type="application/pdf")
                response["Content-Disposition"] = 'inline; filename="cv-preview.pdf"'
            else:
                response = HttpResponse(render_sample_html(version, language))
                response["Content-Security-Policy"] = PREVIEW_CSP
        except (PdfError, RenderError):
            return HttpResponse("L’aperçu du modèle est indisponible.", status=503)
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        return response
