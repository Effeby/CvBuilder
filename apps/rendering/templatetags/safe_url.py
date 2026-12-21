from urllib.parse import urlsplit

from django import template

register = template.Library()


@register.filter
def safe_url(value):
    url = str(value or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    if parsed.username or parsed.password:
        return ""
    return url
