"""Validation du contenu d'un CV (`CV.data`), section par section.

Chaque élément d'une section "liste" reçoit un `id` stable (généré ici s'il manque),
ce qui permet à l'app de modifier/réordonner/supprimer un élément précis.
"""
import uuid

from rest_framework import serializers

YEAR_MONTH = r"^\d{4}(-\d{2})?$"  # "2024" ou "2024-03"


def _text(max_length=200, **kw):
    kw.setdefault("allow_blank", True)
    kw.setdefault("required", False)
    return serializers.CharField(max_length=max_length, **kw)


def _date(**kw):
    return serializers.RegexField(YEAR_MONTH, allow_blank=True, required=False, **kw)


class _Item(serializers.Serializer):
    id = serializers.CharField(max_length=36, required=False)


class BasicsSerializer(serializers.Serializer):
    name = _text(120)
    title = _text(120)
    first_name = _text(120)
    last_name = _text(120)
    birth_date = _date()
    email = serializers.EmailField(allow_blank=True, required=False)
    phone = _text(40)
    location = _text(120)
    address = _text(200)
    postal_code = _text(20)
    city = _text(120)
    nationality = _text(120)
    civil_status = _text(60)
    driving_license = _text(120)
    website = serializers.URLField(max_length=200, allow_blank=True, required=False)
    linkedin = serializers.URLField(max_length=200, allow_blank=True, required=False)
    photo_asset_id = serializers.CharField(max_length=36, allow_null=True, required=False)


class ExperienceSerializer(_Item):
    role = serializers.CharField(max_length=120)
    company = _text(120)
    location = _text(120)
    start = _date()
    end = _date(allow_null=True)
    current = serializers.BooleanField(default=False)
    bullets = serializers.ListField(child=serializers.CharField(max_length=500), max_length=15, required=False)


class EducationSerializer(_Item):
    school = serializers.CharField(max_length=120)
    degree = _text(120)
    field = _text(120)
    start = _date()
    end = _date(allow_null=True)
    description = _text(500)


class SkillGroupSerializer(_Item):
    group = serializers.CharField(max_length=60)
    items = serializers.ListField(child=serializers.CharField(max_length=60), max_length=30)


class LanguageSerializer(_Item):
    name = serializers.CharField(max_length=60)
    level = _text(40)


class CertificationSerializer(_Item):
    name = serializers.CharField(max_length=120)
    issuer = _text(120)
    year = _date()


class ProjectSerializer(_Item):
    name = serializers.CharField(max_length=120)
    description = _text(500)
    url = serializers.URLField(max_length=200, allow_blank=True, required=False)


class CourseSerializer(_Item):
    name = serializers.CharField(max_length=120)
    provider = _text(120)
    start = _date()
    end = _date(allow_null=True)
    description = _text(500)


def _list_of(serializer_cls, max_items=30):
    return lambda: serializers.ListField(child=serializer_cls(), max_length=max_items)


# nom de section → fabrique d'un champ de validation neuf
SECTION_FIELDS = {
    "basics": BasicsSerializer,
    "summary": lambda: serializers.CharField(max_length=2000, allow_blank=True),
    "experiences": _list_of(ExperienceSerializer),
    "education": _list_of(EducationSerializer),
    "skills": _list_of(SkillGroupSerializer),
    "languages": _list_of(LanguageSerializer, 15),
    "certifications": _list_of(CertificationSerializer),
    "projects": _list_of(ProjectSerializer),
    "courses": _list_of(CourseSerializer),
    "interests": lambda: serializers.ListField(
        child=serializers.CharField(max_length=80),
        max_length=30,
    ),
}
LIST_SECTIONS = {"experiences", "education", "skills", "languages", "certifications", "projects", "courses"}


def validate_section(key, value):
    factory = SECTION_FIELDS.get(key)
    if factory is None:
        raise serializers.ValidationError({"section": f"Section inconnue : « {key} »."})
    clean = factory().run_validation(value)
    if key in LIST_SECTIONS:
        clean = [{**item, "id": item.get("id") or str(uuid.uuid4())} for item in clean]
    elif key == "basics":
        clean = dict(clean)
    return clean


def validate_data(data):
    """Valide un `data` complet (création, import)."""
    if not isinstance(data, dict):
        raise serializers.ValidationError("`data` doit être un objet.")
    unknown = set(data) - set(SECTION_FIELDS)
    if unknown:
        raise serializers.ValidationError(f"Sections inconnues : {', '.join(sorted(unknown))}.")
    return {key: validate_section(key, value) for key, value in data.items()}
