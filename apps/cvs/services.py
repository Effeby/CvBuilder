import hashlib
import json

from django.db.models import F
from django.utils import timezone
from rest_framework.exceptions import APIException

from .models import CV


class RevisionConflict(APIException):
    status_code = 409
    default_code = "revision_conflict"
    default_detail = "Ce CV a été modifié depuis un autre appareil. Rechargez-le avant de continuer."


def compute_hash(data, settings, template_version_id, language, title=""):
    """Empreinte de tout ce qui influence le rendu : sert à réutiliser un export déjà généré."""
    payload = json.dumps(
        {"d": data, "s": settings, "t": str(template_version_id), "l": language, "title": title},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def create_cv(*, user, title, template_version, language="fr", data=None, settings=None, source=CV.Source.SCRATCH):
    data = data or {}
    settings = dict(template_version.default_settings) if settings is None else settings
    return CV.objects.create(
        user=user,
        title=title,
        language=language,
        template_version=template_version,
        data=data,
        settings=settings,
        source=source,
        content_hash=compute_hash(data, settings, template_version.pk, language, title),
    )


def update_cv(cv, expected_revision, *, template_version=None, **changes):
    """Mise à jour avec verrou optimiste : échoue (409) si le CV a changé entre-temps."""
    if cv.revision != expected_revision:
        raise RevisionConflict()
    if template_version is not None:
        changes["template_version_id"] = template_version.pk

    new = {
        "title": cv.title,
        "data": cv.data,
        "settings": cv.settings,
        "template_version_id": cv.template_version_id,
        "language": cv.language,
        **changes,
    }
    new["content_hash"] = compute_hash(
        new["data"],
        new["settings"],
        new["template_version_id"],
        new["language"],
        new["title"],
    )

    updated = CV.objects.filter(pk=cv.pk, revision=expected_revision, deleted_at__isnull=True).update(
        revision=F("revision") + 1, updated_at=timezone.now(), **new
    )
    if not updated:
        raise RevisionConflict()
    cv.refresh_from_db()
    return cv
