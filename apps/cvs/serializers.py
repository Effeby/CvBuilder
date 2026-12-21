from django.conf import settings
from rest_framework import serializers

from apps.catalog.models import TemplateVersion
from apps.catalog.settings_validation import check_settings

from .models import CV
from .sections import validate_data

LANGUAGES = ["fr", "en"]


class CVImportUploadSerializer(serializers.Serializer):
    file = serializers.FileField()

    def validate_file(self, uploaded_file):
        if uploaded_file.size > settings.CV_IMPORT_MAX_BYTES:
            raise serializers.ValidationError("Le PDF dépasse la taille maximale autorisée.")
        uploaded_file.seek(0)
        signature = uploaded_file.read(5)
        uploaded_file.seek(0)
        if signature != b"%PDF-":
            raise serializers.ValidationError("Le fichier envoyé n’est pas un PDF valide.")
        return uploaded_file


class CVImportResponseSerializer(serializers.Serializer):
    data = serializers.JSONField()
    raw_text = serializers.CharField()
    warnings = serializers.ListField(child=serializers.CharField())


class CVImportErrorSerializer(serializers.Serializer):
    detail = serializers.CharField()


class CVListSerializer(serializers.ModelSerializer):
    template_id = serializers.UUIDField(source="template_version.template_id", read_only=True)
    template_name = serializers.CharField(source="template_version.template.name", read_only=True)

    class Meta:
        model = CV
        fields = (
            "id", "title", "language", "template_id", "template_name", "source",
            "revision", "updated_at", "deleted_at", "purge_after",
        )


class CVDetailSerializer(CVListSerializer):
    template_version_number = serializers.IntegerField(source="template_version.version", read_only=True)
    photo_url = serializers.SerializerMethodField()

    class Meta(CVListSerializer.Meta):
        fields = CVListSerializer.Meta.fields + ("template_version_number", "data", "settings", "photo_url", "created_at")

    def get_photo_url(self, obj):
        if not hasattr(obj, "photo") or not obj.photo.image:
            return None
        request = self.context.get("request")
        url = obj.photo.image.url
        return request.build_absolute_uri(url) if request else url


def _published_version_or_error(template_id):
    version = TemplateVersion.latest_published(template_id)
    if version is None:
        raise serializers.ValidationError({"template_id": "Modèle introuvable ou non publié."})
    return version


class CVCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=120)
    template_id = serializers.UUIDField()
    language = serializers.ChoiceField(choices=LANGUAGES, default="fr")
    source = serializers.ChoiceField(choices=CV.Source.choices, default=CV.Source.SCRATCH)
    data = serializers.JSONField(required=False, default=dict)

    def validate_data(self, value):
        return validate_data(value)

    def validate(self, attrs):
        attrs["template_version"] = _published_version_or_error(attrs.pop("template_id"))
        return attrs


class CVUpdateSerializer(serializers.Serializer):
    """PATCH : titre, langue, modèle et réglages (le contenu passe par /sections/<nom>/)."""

    revision = serializers.IntegerField(min_value=1)
    title = serializers.CharField(max_length=120, required=False)
    language = serializers.ChoiceField(choices=LANGUAGES, required=False)
    template_id = serializers.UUIDField(required=False)
    settings = serializers.JSONField(required=False)

    def validate(self, attrs):
        cv = self.context["cv"]
        version = cv.template_version
        base = cv.settings

        if "template_id" in attrs:
            version = _published_version_or_error(attrs.pop("template_id"))
            attrs["template_version"] = version
            # on garde les choix de l'utilisateur qui existent aussi dans le nouveau modèle
            base = {k: cv.settings.get(k, default) for k, default in version.default_settings.items()}
            attrs["settings"] = {**base, **(attrs["settings"] if isinstance(attrs.get("settings"), dict) else {})}
        elif "settings" in attrs:
            if not isinstance(attrs["settings"], dict):
                raise serializers.ValidationError({"settings": "Les réglages doivent être un objet."})
            attrs["settings"] = {**base, **attrs["settings"]}

        if "settings" in attrs:
            clean, errors = check_settings(version.settings_schema, attrs["settings"])
            if errors:
                raise serializers.ValidationError({"settings": errors})
            attrs["settings"] = clean
        return attrs


class SectionUpdateSerializer(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)
    value = serializers.JSONField()
