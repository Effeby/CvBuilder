import json
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse
from django.utils.html import escape
from django.views.decorators.cache import never_cache

from apps.catalog.models import TemplateVersion
from apps.cvs.models import CV
from apps.rendering.engine import RenderError, render_cv_html
from apps.rendering.pdf import PdfError, render_cv_pdf
from apps.rendering.validators import validate_template_source

TEMPLATES_DIR = Path(settings.BASE_DIR) / "cv_templates"
PREVIEW_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:"


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise Http404("Fichiers de modèle invalides ou incomplets.") from exc


@never_cache
def template_file_preview(request, slug):
    folder = TEMPLATES_DIR / slug
    if not folder.is_dir() or folder.parent != TEMPLATES_DIR:
        raise Http404("Modèle introuvable.")
    meta = _read_json(folder / "meta.json")
    if meta.get("slug") != slug:
        raise Http404("Modèle introuvable.")
    layout = meta.get("layout")
    if not isinstance(layout, str) or Path(layout).name != layout:
        raise Http404("Layout invalide.")
    layout_dir = TEMPLATES_DIR / "_layouts"
    try:
        html_source = (layout_dir / f"{layout}.html").read_text(encoding="utf-8")
        css_source = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (TEMPLATES_DIR / "_base.css", layout_dir / f"{layout}.css", folder / "theme.css")
        )
        data = _read_json(folder / "demo_data.json")
        schema = _read_json(folder / "settings_schema.json")
        defaults = _read_json(folder / "default_settings.json")
    except OSError as exc:
        raise Http404("Fichiers de modèle incomplets.") from exc
    try:
        validate_template_source(html_source, css_source)
        version = TemplateVersion(
            html_source=html_source,
            css_source=css_source,
            settings_schema=schema,
            default_settings=defaults,
        )
        cv = CV(title=meta.get("name", slug), language="fr", template_version=version, data=data, settings=defaults)
        cv.template_slug = slug
        if request.GET.get("pdf") == "1":
            response = HttpResponse(render_cv_pdf(cv), content_type="application/pdf")
            response["Content-Disposition"] = f'inline; filename="{escape(slug)}-preview.pdf"'
        else:
            response = HttpResponse(render_cv_html(cv), content_type="text/html; charset=utf-8")
            response["Content-Security-Policy"] = PREVIEW_CSP
    except (RenderError, PdfError, ValueError, TypeError):
        return HttpResponse("L’aperçu du modèle est indisponible.", status=503)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "no-store"
    return response
