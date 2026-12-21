import re
from html import escape
from html.parser import HTMLParser

import tinycss2
from django.core.exceptions import ValidationError
from jinja2 import nodes
from jinja2.exceptions import TemplateSyntaxError

from .environment import TEMPLATE_ENVIRONMENT

ALLOWED_TAGS = {
    "a", "article", "aside", "b", "blockquote", "br", "caption", "div", "em", "footer", "h1", "h2",
    "h3", "h4", "h5", "h6", "header", "hr", "i", "img", "li", "main", "ol", "p", "section", "small",
    "span", "strong", "table", "tbody", "td", "th", "thead", "tr", "ul",
}
SAFE_HREF_EXPRESSION = re.compile(r"^\{\{\s*[\w.]+\s*\|\s*safe_url\s*\}\}$")
SAFE_IMAGE_EXPRESSION = re.compile(r"^\{\{\s*b\.photo_data_uri\s*\}\}$")
ALLOWED_ATTRIBUTES = {
    "alt", "class", "colspan", "dir", "height", "href", "id", "lang", "rel", "role", "rowspan",
    "scope", "src", "target", "title", "width",
}
SAFE_DATA_URI = re.compile(
    r"^data:(?:image/(?:png|jpeg|gif|webp)|font/(?:woff2?|ttf|otf));base64,[A-Za-z0-9+/=]+$",
    re.IGNORECASE,
)

ALLOWED_TESTS = {
    "boolean", "defined", "divisibleby", "equalto", "even", "false", "float", "integer", "iterable",
    "mapping", "none", "number", "odd", "sameas", "sequence", "string", "true", "undefined",
}
ALLOWED_NODES = (
    nodes.Template, nodes.Output, nodes.TemplateData, nodes.Name, nodes.Getattr, nodes.Getitem,
    nodes.Const, nodes.For, nodes.If, nodes.Filter, nodes.Test, nodes.Compare, nodes.Operand,
    nodes.And, nodes.Or, nodes.Not, nodes.List, nodes.Tuple, nodes.Dict, nodes.CondExpr,
    nodes.Assign,
)


class _MarkupValidator(HTMLParser):
    def __init__(self, allow_external_resources=False):
        super().__init__(convert_charrefs=True)
        self.allow_external_resources = allow_external_resources
        self.errors = []

    def handle_starttag(self, tag, attrs):
        self._check_tag(tag, attrs)

    def handle_startendtag(self, tag, attrs):
        self._check_tag(tag, attrs)

    def _check_tag(self, tag, attrs):
        if tag not in ALLOWED_TAGS and not (tag == "link" and self.allow_external_resources):
            self.errors.append(f"Tag HTML interdit : <{tag}>.")
            return
        for name, value in attrs:
            value = value or ""
            if name.startswith("on"):
                self.errors.append("Les attributs JavaScript sont interdits.")
            elif name == "style":
                self.errors.append("Utilisez la feuille CSS du modèle, pas les styles inline.")
            elif tag == "link" and self.allow_external_resources:
                continue
            elif name not in ALLOWED_ATTRIBUTES and not name.startswith(("aria-", "data-")):
                self.errors.append(f"Attribut HTML interdit : {name}.")
            elif name == "href":
                if "{{" in value:
                    if not SAFE_HREF_EXPRESSION.fullmatch(value.strip()):
                        self.errors.append("Les liens dynamiques doivent utiliser le filtre safe_url.")
                elif not value.startswith("#") and not self._is_safe_relative_url(value):
                    self.errors.append("Les liens externes sont interdits.")
            elif name == "src":
                if tag != "img":
                    self.errors.append("Les images doivent être intégrées au modèle en data URI.")
                elif not self.allow_external_resources:
                    is_static_data_uri = bool(SAFE_DATA_URI.fullmatch(value.strip()))
                    is_dynamic_photo = bool(SAFE_IMAGE_EXPRESSION.fullmatch(value.strip()))
                    if not is_static_data_uri and not is_dynamic_photo:
                        self.errors.append("Les images doivent être intégrées au modèle en data URI.")

    @staticmethod
    def _is_safe_relative_url(value):
        value = value.strip()
        return (
            bool(value)
            and not value.startswith(("//", "/", "\\"))
            and not re.match(r"^[a-z][a-z0-9+.-]*:", value, re.I)
        )


def _validate_css_tokens(tokens, allow_external_resources=False):
    external_resources = False
    for token in tokens:
        if token.type == "error":
            raise ValidationError(f"CSS invalide : {token.message}")
        if token.type == "url":
            if SAFE_DATA_URI.fullmatch(token.value.strip()):
                continue
            if allow_external_resources:
                external_resources = True
            else:
                _validate_data_uri(token.value)
        elif token.type == "function":
            name = token.lower_name
            if name in {"expression", "-moz-binding"}:
                raise ValidationError("Fonction CSS dangereuse interdite.")
            if name == "url":
                value = tinycss2.serialize(token.arguments).strip().strip("\"'")
                if SAFE_DATA_URI.fullmatch(value):
                    continue
                if allow_external_resources:
                    external_resources = True
                else:
                    _validate_data_uri(value)
            external_resources = _validate_css_tokens(token.arguments, allow_external_resources) or external_resources
        elif token.type.endswith(" block"):
            external_resources = (
                _validate_css_tokens(token.content, allow_external_resources) or external_resources
            )
    return external_resources


def _validate_data_uri(value):
    if not SAFE_DATA_URI.fullmatch(value.strip()):
        raise ValidationError("Les ressources externes ou URL CSS sont interdites.")


def _validate_css(css, allow_external_resources=False):
    if re.search(r"</\s*style", css, re.IGNORECASE):
        raise ValidationError("Fermeture de style interdite dans le CSS.")
    rules = tinycss2.parse_stylesheet(css, skip_whitespace=True, skip_comments=True)
    external_resources = False
    for rule in rules:
        if rule.type == "error":
            raise ValidationError(f"CSS invalide : {rule.message}")
        if rule.type == "at-rule":
            if rule.lower_at_keyword == "import" and allow_external_resources:
                external_resources = True
                continue
            if rule.lower_at_keyword not in {"font-face", "media", "page", "supports"}:
                raise ValidationError(f"Règle CSS @{rule.at_keyword} interdite.")
            external_resources = (
                _validate_css_tokens(rule.prelude, allow_external_resources) or external_resources
            )
            if rule.content is not None:
                external_resources = (
                    _validate_css_tokens(rule.content, allow_external_resources) or external_resources
                )
        elif rule.type == "qualified-rule":
            external_resources = (
                _validate_css_tokens(rule.prelude, allow_external_resources) or external_resources
            )
            external_resources = (
                _validate_css_tokens(rule.content, allow_external_resources) or external_resources
            )
        else:
            raise ValidationError("Règle CSS inconnue.")
    return external_resources


def _validate_template_nodes(root):
    for node in root.iter_child_nodes():
        if not isinstance(node, ALLOWED_NODES):
            raise ValidationError(f"Expression de modèle non autorisée : {node.__class__.__name__}.")
        if isinstance(node, nodes.Name) and node.name.startswith("_"):
            raise ValidationError("Les noms privés sont interdits dans les modèles.")
        if isinstance(node, nodes.Getattr) and node.attr.startswith("_"):
            raise ValidationError("L'accès aux attributs privés est interdit dans les modèles.")
        if isinstance(node, nodes.Filter) and node.name not in TEMPLATE_ENVIRONMENT.filters:
            raise ValidationError(f"Filtre de modèle interdit : {node.name}.")
        if isinstance(node, nodes.Test) and node.name not in ALLOWED_TESTS:
            raise ValidationError(f"Test de modèle interdit : {node.name}.")
        _validate_template_nodes(node)


def validate_template_source(html_source, css_source="", allow_external_resources=False):
    parser = _MarkupValidator(allow_external_resources=allow_external_resources)
    parser.feed(html_source)
    parser.close()
    if parser.errors:
        raise ValidationError({"html_source": parser.errors})
    try:
        parsed = TEMPLATE_ENVIRONMENT.parse(html_source)
        _validate_template_nodes(parsed)
    except TemplateSyntaxError as exc:
        raise ValidationError({"html_source": str(exc)}) from exc
    return _validate_css(css_source, allow_external_resources=allow_external_resources)


class _ExternalResourceStripper(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "link":
            return
        if tag == "img" and not self._has_data_source(attrs):
            return
        self.parts.append(self._start_tag(tag, attrs))

    def handle_startendtag(self, tag, attrs):
        if tag == "link":
            return
        if tag == "img" and not self._has_data_source(attrs):
            return
        self.parts.append(self._start_tag(tag, attrs, close=True))

    @staticmethod
    def _has_data_source(attrs):
        return any(
            name == "src" and SAFE_DATA_URI.fullmatch((value or "").strip())
            for name, value in attrs
        )

    def _start_tag(self, tag, attrs, close=False):
        safe_attrs = []
        for name, value in attrs:
            value = value or ""
            if name == "src" and not SAFE_DATA_URI.fullmatch(value.strip()):
                continue
            safe_attrs.append(f' {name}="{escape(value, quote=True)}"')
        return f"<{tag}{''.join(safe_attrs)}{' /' if close else ''}>"

    def handle_endtag(self, tag):
        if tag != "link":
            self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append(f"&{name};")

    def handle_charref(self, name):
        self.parts.append(f"&#{name};")


def strip_external_resources(html_source):
    parser = _ExternalResourceStripper()
    parser.feed(html_source)
    parser.close()
    return "".join(parser.parts)
