from datetime import timedelta
import logging

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.serializers import ImageField
from drf_spectacular.utils import extend_schema

from apps.rendering.engine import RenderError, render_cv_html
from apps.rendering.pdf import PdfError, render_cv_pdf

from .importers import PdfImportError, preview_pdf_import
from .models import CV, CVPhoto
from .sections import validate_section
from .serializers import (
    CVCreateSerializer,
    CVDetailSerializer,
    CVImportErrorSerializer,
    CVImportResponseSerializer,
    CVImportUploadSerializer,
    CVListSerializer,
    CVUpdateSerializer,
    SectionUpdateSerializer,
)
from .services import create_cv, update_cv
from .throttles import CVImportRateThrottle, PreviewRateThrottle

logger = logging.getLogger(__name__)


class CVViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return CV.objects.none()
        # Toujours filtré par propriétaire : le CV d'un autre utilisateur renvoie 404, jamais 403.
        qs = CV.objects.filter(user=self.request.user).select_related("template_version__template")
        if self.action == "restore":
            return qs.trashed()
        if self.action == "list" and self.request.query_params.get("trashed") == "true":
            return qs.trashed().order_by("-deleted_at")
        return qs.alive().order_by("-updated_at")

    def get_serializer_class(self):
        return CVListSerializer if self.action == "list" else CVDetailSerializer

    def _check_quota(self):
        if CV.objects.filter(user=self.request.user).alive().count() >= settings.MAX_CVS_PER_USER:
            raise ValidationError({"detail": "Nombre maximum de CV atteint.", "code": "cv_limit_reached"})

    # --- création / modification -------------------------------------
    def create(self, request):
        self._check_quota()
        serializer = CVCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cv = create_cv(user=request.user, **serializer.validated_data)
        return Response(CVDetailSerializer(cv).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=CVImportUploadSerializer,
        responses={200: CVImportResponseSerializer, 422: CVImportErrorSerializer},
    )
    @action(
        detail=False,
        methods=["post"],
        url_path="import/preview",
        parser_classes=[MultiPartParser],
        throttle_classes=[CVImportRateThrottle],
    )
    def import_preview(self, request):
        serializer = CVImportUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = preview_pdf_import(serializer.validated_data["file"])
        except PdfImportError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        response = Response(result)
        response["Cache-Control"] = "private, no-store"
        return response

    def partial_update(self, request, *args, **kwargs):
        cv = self.get_object()
        serializer = CVUpdateSerializer(data=request.data, context={"cv": cv})
        serializer.is_valid(raise_exception=True)
        changes = dict(serializer.validated_data)
        revision = changes.pop("revision")
        cv = update_cv(cv, revision, **changes)
        return Response(CVDetailSerializer(cv).data)

    @action(detail=True, methods=["put"], url_path=r"sections/(?P<section>[a-z_]+)")
    def put_section(self, request, section=None, **kwargs):
        """Remplace une section entière (experiences, education, skills…)."""
        cv = self.get_object()
        serializer = SectionUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        value = validate_section(section, serializer.validated_data["value"])
        cv = update_cv(cv, serializer.validated_data["revision"], data={**cv.data, section: value})
        return Response(CVDetailSerializer(cv).data)

    @action(detail=True, methods=["post"])
    def duplicate(self, request, **kwargs):
        self._check_quota()
        cv = self.get_object()
        copy = create_cv(
            user=request.user,
            title=f"{cv.title} (copie)"[:120],
            template_version=cv.template_version,
            language=cv.language,
            data=cv.data,
            settings=cv.settings,
            source=cv.source,
        )
        return Response(CVDetailSerializer(copy).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], throttle_classes=[PreviewRateThrottle])
    def preview(self, request, **kwargs):
        cv = self.get_object()
        cache_key = f"cv-preview:{cv.pk}:{cv.template_version_id}:{cv.content_hash}"
        html = cache.get(cache_key)
        if html is None:
            try:
                html = render_cv_html(cv)
            except RenderError:
                logger.warning("CV preview rendering failed for cv=%s", cv.pk)
                return Response(
                    {"detail": "L’aperçu de ce CV est temporairement indisponible."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )
            cache.set(cache_key, html, timeout=settings.PREVIEW_CACHE_SECONDS)
        response = Response({"html": html, "revision": cv.revision})
        response["Cache-Control"] = "private, no-store"
        response["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'self'"
        return response

    @action(detail=True, methods=["get"], throttle_classes=[PreviewRateThrottle])
    def pdf(self, request, **kwargs):
        cv = self.get_object()
        try:
            content = render_cv_pdf(cv)
        except (PdfError, RenderError):
            logger.warning("CV PDF rendering failed for cv=%s", cv.pk)
            return Response(
                {"detail": "Le téléchargement PDF est temporairement indisponible."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="cv-{cv.pk}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response

    @action(
        detail=True,
        methods=["post", "delete"],
        url_path="photo",
        parser_classes=[MultiPartParser],
    )
    def photo(self, request, **kwargs):
        cv = self.get_object()
        if request.method == "DELETE":
            if hasattr(cv, "photo"):
                cv.photo.image.delete(save=False)
                cv.photo.delete()
            data = dict(cv.data)
            basics = dict(data.get("basics") or {})
            basics.pop("photo_asset_id", None)
            data["basics"] = basics
            cv = update_cv(cv, cv.revision, data=data)
            return Response({"photo_url": None}, status=status.HTTP_200_OK)

        uploaded = request.FILES.get("photo")
        if uploaded is None:
            raise ValidationError({"photo": "Une image est requise."})
        if uploaded.size > settings.CV_IMPORT_MAX_BYTES:
            raise ValidationError({"photo": "La photo dépasse la taille maximale autorisée de 5 Mo."})
        try:
            uploaded = ImageField(max_length=255).run_validation(uploaded)
        except Exception as exc:
            raise ValidationError({"photo": "Une image JPG, PNG, GIF ou WebP valide est requise."}) from exc

        photo, _ = CVPhoto.objects.update_or_create(cv=cv, defaults={"image": uploaded})
        data = dict(cv.data)
        basics = dict(data.get("basics") or {})
        basics["photo_asset_id"] = str(photo.pk)
        data["basics"] = basics
        cv = update_cv(cv, cv.revision, data=data)
        photo_url = request.build_absolute_uri(cv.photo.image.url)
        return Response(
            {"photo_asset_id": str(photo.pk), "photo_url": photo_url},
            status=status.HTTP_200_OK,
        )

    # --- corbeille (suppression définitive après 30 jours) -----------
    def destroy(self, request, *args, **kwargs):
        cv = self.get_object()
        now = timezone.now()
        CV.objects.filter(pk=cv.pk).update(
            deleted_at=now, purge_after=now + timedelta(days=settings.CV_TRASH_RETENTION_DAYS)
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def restore(self, request, **kwargs):
        cv = self.get_object()
        self._check_quota()
        CV.objects.filter(pk=cv.pk).update(deleted_at=None, purge_after=None)
        cv.refresh_from_db()
        return Response(CVDetailSerializer(cv).data)
