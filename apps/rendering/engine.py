import base64
import mimetypes
import re

from django.core.exceptions import ValidationError
from django.utils.html import escape
from jinja2.exceptions import TemplateError

from apps.catalog.settings_validation import check_settings

from .environment import TEMPLATE_ENVIRONMENT
from .validators import strip_external_resources, validate_template_source


class RenderError(Exception):
    pass


SECTION_ORDER = (
    "summary",
    "experiences",
    "education",
    "skills",
    "projects",
    "certifications",
    "languages",
    "courses",
    "interests",
)

SECTION_LABELS = {
    "fr": {
        "summary": "Profil",
        "experiences": "Expériences professionnelles",
        "education": "Formation",
        "skills": "Compétences",
        "projects": "Projets",
        "certifications": "Certifications",
        "languages": "Langues",
        "courses": "Cours",
        "interests": "Centres d’intérêt",
        "present": "Actuel",
    },
    "en": {
        "summary": "Profile",
        "experiences": "Experience",
        "education": "Education",
        "skills": "Skills",
        "projects": "Projects",
        "certifications": "Certifications",
        "languages": "Languages",
        "courses": "Courses",
        "interests": "Interests",
        "present": "Present",
    },
}

BASE_CSS = """
@page { size: A4; margin: 14mm; }
body { margin: 0; color: #202b3c; font-family: var(--font), sans-serif; font-size: var(--font-size); }
h1, h2, h3 { color: var(--primary-color); }
a { color: var(--primary-color); }
"""

FONT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ,_-]{0,39}$")


def _settings_for_render(version, values):
    defaults, default_errors = check_settings(version.settings_schema or {}, version.default_settings or {})
    if default_errors:
        defaults = {}
    clean, errors = check_settings(version.settings_schema or {}, values if isinstance(values, dict) else {})
    if errors:
        clean = {}
    return {**defaults, **clean}


def _populated(value):
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return bool(value)
    return value is not None


def _section_list(cv, values):
    data = cv.data if isinstance(cv.data, dict) else {}
    settings = values.get("section_order")
    requested = settings if isinstance(settings, list) else []
    ordered = []
    for key in (*requested, *SECTION_ORDER):
        if key in SECTION_ORDER and key not in ordered:
            ordered.append(key)
    hidden = set(values.get("hidden_sections", []))
    return [key for key in ordered if key not in hidden and _populated(data.get(key))]


def _css_for_render(version, values, css_source=None):
    color = values.get("primary_color", "#1F4E79")
    font = values.get("font", "Inter")
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        color = "#1F4E79"
    if not isinstance(font, str) or not FONT_NAME.fullmatch(font):
        font = "Inter"
    font_size = values.get("font_size", 11)
    if not isinstance(font_size, (int, float)) or isinstance(font_size, bool) or not 6 <= font_size <= 36:
        font_size = 11
    substitutions = {
        "var(--primary-color)": color,
        "var(--font)": f'"{font}"',
        "var(--font-size)": f"{font_size}pt",
        "var(--page-side)": "16mm",
        "var(--space-section)": "7mm",
        "var(--space-item)": "4mm",
    }
    css = version.css_source if css_source is None else css_source
    css = css or ""
    for variable, value in substitutions.items():
        css = css.replace(variable, value)
    return (
        f':root{{--primary-color:{color};--font:"{font}";--font-size:{font_size}pt;}}\n'
        f"{BASE_CSS}\n{css}"
        "\n.cv-page-frame {"
        "position: fixed;"
        "left: 5mm;"
        "right: 5mm;"
        "top: 5mm;"
        "bottom: 5mm;"
        "border: 0.6pt solid #e8ecf2;"
        "z-index: -1;"
        "}"
    )


def render_cv_html(cv, *, allow_external_resources=False):
    version = cv.template_version
    try:
        external_css_resources = validate_template_source(
            version.html_source,
            version.css_source,
            allow_external_resources=allow_external_resources,
        )
        values = _settings_for_render(version, cv.settings)
        data = dict(cv.data) if isinstance(cv.data, dict) else {}
        data.setdefault("basics", {})
        basics = dict(data.get("basics") or {})
        photo = cv.photo if hasattr(cv, "photo") else None
        if photo and photo.image:
            photo.image.open("rb")
            content = photo.image.read()
            photo.image.close()
            content_type = mimetypes.guess_type(photo.image.name)[0] or "application/octet-stream"
            if content_type in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
                basics["photo_asset_id"] = str(photo.pk)
                basics["photo_data_uri"] = (
                    f"data:{content_type};base64,{base64.b64encode(content).decode('ascii')}"
                )
        data["basics"] = basics
        labels = SECTION_LABELS.get(cv.language, SECTION_LABELS["fr"])
        rendered = TEMPLATE_ENVIRONMENT.from_string(version.html_source).render(
            data=data,
            basics=data.get("basics", {}),
            sections=_section_list(cv, values),
            labels=labels,
            lang=cv.language,
            settings=values,
            template_slug=getattr(cv, "template_slug", None)
            or getattr(getattr(version, "template", None), "slug", ""),
        )
        if allow_external_resources:
            rendered = strip_external_resources(rendered)
        css_source = "" if external_css_resources else version.css_source
        css = _css_for_render(version, values, css_source)
        language = cv.language if cv.language in SECTION_LABELS else "fr"
        return (
            f'<!doctype html><html lang="{language}"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; img-src data:; font-src data:; style-src \'unsafe-inline\';">'
            f"<title>{escape(cv.title)}</title><style>{css}</style></head>"
            f"<body><div class=\"cv-page-frame\">&nbsp;</div>"
            f"<main class=\"cv-document\">{rendered}</main></body></html>"
        )
    except (TemplateError, ValidationError, TypeError, ValueError, UnicodeError) as exc:
        raise RenderError("Le modèle de CV ne peut pas être rendu.") from exc
