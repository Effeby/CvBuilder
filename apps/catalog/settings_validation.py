"""Validation des réglages de personnalisation d'un CV contre le `settings_schema` d'un template.

Ces valeurs finissent dans du CSS/HTML au moment du rendu PDF : on n'accepte donc
que des valeurs typées et bornées par le schéma, jamais de texte libre.

Format du schéma (TemplateVersion.settings_schema) :
    {
      "primary_color": {"type": "color"},
      "font":          {"type": "choice", "choices": ["Inter", "Lato"]},
      "font_size":     {"type": "number", "min": 9, "max": 13},
      "show_photo":    {"type": "bool"},
      "section_order": {"type": "sections", "choices": ["summary", "experiences", ...]}
    }
"""
import re

HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def check_settings(schema, values):
    """Retourne (valeurs_nettoyées, erreurs). `erreurs` est un dict clé → message."""
    if not isinstance(values, dict):
        return {}, {"_": "Les réglages doivent être un objet."}
    clean, errors = {}, {}
    for key, value in values.items():
        rule = schema.get(key)
        if rule is None:
            errors[key] = "Réglage inconnu pour ce modèle."
            continue
        kind = rule.get("type")
        ok = False
        if kind == "color":
            ok = isinstance(value, str) and bool(HEX_COLOR.match(value))
        elif kind == "choice":
            ok = isinstance(value, str) and value in rule.get("choices", [])
        elif kind == "bool":
            ok = isinstance(value, bool)
        elif kind == "number":
            ok = _is_number(value) and rule.get("min", float("-inf")) <= value <= rule.get("max", float("inf"))
        elif kind == "sections":
            allowed = rule.get("choices", [])
            ok = (
                isinstance(value, list)
                and all(isinstance(v, str) and v in allowed for v in value)
                and len(set(value)) == len(value)
            )
        if ok:
            clean[key] = value
        else:
            errors[key] = "Valeur invalide."
    return clean, errors
