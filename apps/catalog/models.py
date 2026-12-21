import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.rendering.validators import validate_template_source

from .settings_validation import check_settings


def default_export_formats():
    return ["pdf"]


class Category(models.Model):
    slug = models.SlugField(unique=True)
    label = models.CharField(max_length=80)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "label"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.label


class Template(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        PUBLISHED = "published", "Publié"
        ARCHIVED = "archived", "Archivé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    category = models.CharField(max_length=40, blank=True)
    tags = models.ManyToManyField(Category, blank=True, related_name="templates")
    is_premium = models.BooleanField(default=False)
    has_photo = models.BooleanField(default=False)
    export_formats = models.JSONField(default=default_export_formats)
    layout = models.CharField(max_length=60, default="single-column")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    sort_order = models.PositiveIntegerField(default=0)
    thumbnail = models.ImageField(upload_to="templates/thumbnails/", blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self):
        return self.name

    def latest_version(self):
        """Dernière version publiée (utilise le prefetch de `versions` s'il existe)."""
        published = [v for v in self.versions.all() if v.published_at]
        return max(published, key=lambda v: v.version, default=None)


class TemplateVersion(models.Model):
    template = models.ForeignKey(Template, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveIntegerField(default=1)
    html_source = models.TextField()
    css_source = models.TextField(blank=True)
    settings_schema = models.JSONField(default=dict, blank=True)
    default_settings = models.JSONField(default=dict, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["template", "-version"]
        constraints = [models.UniqueConstraint(fields=["template", "version"], name="uniq_template_version")]

    def __str__(self):
        return f"{self.template.name} v{self.version}"

    @classmethod
    def latest_published(cls, template_id):
        return (
            cls.objects.select_related("template")
            .filter(template_id=template_id, template__status=Template.Status.PUBLISHED, published_at__isnull=False)
            .order_by("-version")
            .first()
        )

    def _already_published(self):
        return bool(self.pk) and TemplateVersion.objects.filter(pk=self.pk, published_at__isnull=False).exists()

    def clean(self):
        if self._already_published():
            raise ValidationError("Une version publiée est immuable : créez une nouvelle version.")
        _, errors = check_settings(self.settings_schema or {}, self.default_settings or {})
        if errors:
            raise ValidationError({"default_settings": f"Incompatible avec le schéma : {errors}"})
        validate_template_source(self.html_source, self.css_source)

    def save(self, *args, **kwargs):
        if self._already_published():
            raise ValidationError("Une version publiée est immuable : créez une nouvelle version.")
        super().save(*args, **kwargs)
