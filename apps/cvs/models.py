import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone


class CVQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(deleted_at__isnull=True)

    def trashed(self):
        """CV à la corbeille et encore restaurables (la purge définitive passe après `purge_after`)."""
        return self.filter(deleted_at__isnull=False, purge_after__gt=timezone.now())


class CV(models.Model):
    class Source(models.TextChoices):
        SCRATCH = "scratch", "Créé de zéro"
        IMPORT = "import", "Importé"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="cvs")
    title = models.CharField(max_length=120)
    language = models.CharField(max_length=8, default="fr")
    template_version = models.ForeignKey("catalog.TemplateVersion", on_delete=models.PROTECT, related_name="cvs")
    data = models.JSONField(default=dict, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.SCRATCH)
    revision = models.PositiveIntegerField(default=1)
    content_hash = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)
    purge_after = models.DateTimeField(null=True, blank=True)

    objects = CVQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(
                fields=["user", "-updated_at"],
                condition=Q(deleted_at__isnull=True),
                name="cv_user_updated_alive",
            ),
            models.Index(fields=["purge_after"], condition=Q(purge_after__isnull=False), name="cv_purge_after"),
        ]

    def __str__(self):
        return f"{self.title} ({self.user_id})"


class CVPhoto(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cv = models.OneToOneField(CV, on_delete=models.CASCADE, related_name="photo")
    image = models.ImageField(upload_to="cv/photos/")
    created_at = models.DateTimeField(auto_now_add=True)
