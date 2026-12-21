from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Category, Template


class TemplateCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("slug", "label")


class TemplateListSerializer(serializers.ModelSerializer):
    version = serializers.SerializerMethodField()
    tags = serializers.SlugRelatedField(many=True, read_only=True, slug_field="slug")
    colors = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()

    class Meta:
        model = Template
        fields = (
            "id", "slug", "name", "description", "tags", "is_premium", "has_photo",
            "export_formats", "colors", "thumbnail_url", "category", "thumbnail", "version",
        )

    @extend_schema_field(OpenApiTypes.INT)
    def get_version(self, obj):
        return obj.latest_version().version

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_colors(self, obj):
        version = obj.latest_version()
        if version is None:
            return []
        return version.settings_schema.get("primary_color", {}).get("palette", [])

    @extend_schema_field({"type": "string", "format": "uri", "nullable": True})
    def get_thumbnail_url(self, obj):
        if not obj.thumbnail:
            return None
        url = obj.thumbnail.url
        request = self.context.get("request")
        return request.build_absolute_uri(url) if request else url


class TemplateDetailSerializer(TemplateListSerializer):
    settings_schema = serializers.SerializerMethodField()
    default_settings = serializers.SerializerMethodField()

    class Meta(TemplateListSerializer.Meta):
        fields = TemplateListSerializer.Meta.fields + ("settings_schema", "default_settings")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_settings_schema(self, obj):
        return obj.latest_version().settings_schema

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_default_settings(self, obj):
        return obj.latest_version().default_settings
