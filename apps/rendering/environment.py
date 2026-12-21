import re

from jinja2 import Undefined, pass_context
from jinja2.sandbox import SandboxedEnvironment

from .labels import MONTHS
from .templatetags.safe_url import safe_url

_YEAR_MONTH = re.compile(r"^(\d{4})(?:-(\d{2}))?$")


class CVTemplateEnvironment(SandboxedEnvironment):
    def is_safe_attribute(self, obj, attr, value):
        return not attr.startswith("_") and not callable(value)

    def is_safe_callable(self, obj):
        return False


@pass_context
def date_label(context, value):
    match = _YEAR_MONTH.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return ""
    year, month = match.groups()
    language = context.get("lang", "fr")
    if month and 1 <= int(month) <= 12:
        return f"{MONTHS.get(language, MONTHS['fr'])[int(month) - 1]} {year}"
    return year


def date_numeric(value):
    """'2023-01' -> '01/2023' ; '2023' -> '2023'."""
    match = _YEAR_MONTH.fullmatch(value) if isinstance(value, str) else None
    if not match:
        return ""
    year, month = match.groups()
    if month and 1 <= int(month) <= 12:
        return f"{month}/{year}"
    return year


def first_word(value):
    parts = value.split() if isinstance(value, str) else []
    return parts[0] if parts else ""


def other_words(value):
    parts = value.split() if isinstance(value, str) else []
    return " ".join(parts[1:])


_LEVELS = (
    ("lv5", ("natif", "native", "maternel", "bilingue", "c2")),
    ("lv4", ("courant", "fluent", "avancé", "avance", "advanced", "c1", "professionnel", "b2")),
    ("lv2", ("débutant", "debutant", "beginner", "élémentaire", "elementaire", "basic", "scolaire", "a2")),
    ("lv1", ("notion", "a1")),
)


def level_class(value):
    """Maps a language level to a bar-width CSS class (lv1..lv5)."""
    text = value.lower() if isinstance(value, str) else ""
    for css_class, keywords in _LEVELS:
        if any(word in text for word in keywords):
            return css_class
    return "lv3"


def create_environment():
    environment = CVTemplateEnvironment(autoescape=True, undefined=Undefined)
    allowed_filters = {
        "capitalize",
        "date_label",
        "date_numeric",
        "default",
        "e",
        "escape",
        "first_word",
        "length",
        "join",
        "level_class",
        "lower",
        "other_words",
        "safe_url",
        "title",
        "trim",
        "upper",
    }
    environment.filters = {
        name: filter_function
        for name, filter_function in environment.filters.items()
        if name in allowed_filters
    }
    environment.filters["safe_url"] = safe_url
    environment.filters["date_label"] = date_label
    environment.filters["date_numeric"] = date_numeric
    environment.filters["first_word"] = first_word
    environment.filters["other_words"] = other_words
    environment.filters["level_class"] = level_class
    environment.globals.clear()
    return environment


TEMPLATE_ENVIRONMENT = create_environment()
