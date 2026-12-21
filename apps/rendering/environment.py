from jinja2 import Undefined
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


def create_environment():
    environment = CVTemplateEnvironment(autoescape=True, undefined=Undefined)
    allowed_filters = {
        "capitalize",
        "date_label",
        "default",
        "e",
        "escape",
        "length",
        "join",
        "lower",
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
    environment.globals.clear()
    return environment


TEMPLATE_ENVIRONMENT = create_environment()
