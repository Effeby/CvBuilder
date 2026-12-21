from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema

from .models import Category, Template
from .serializers import TemplateCategorySerializer, TemplateDetailSerializer, TemplateListSerializer


class TemplateViewSet(viewsets.ReadOnlyModelViewSet):
    """Catalogue des modèles publiés (création/édition : uniquement via l'admin Django)."""

    pagination_class = None

    def get_queryset(self):
        queryset = (
            Template.objects.filter(status=Template.Status.PUBLISHED, versions__published_at__isnull=False)
            .distinct()
            .prefetch_related("versions", "tags")
        )
        tag = self.request.query_params.get("tag")
        if tag:
            queryset = queryset.filter(tags__slug=tag)
        return queryset

    def get_serializer_class(self):
        return TemplateListSerializer if self.action == "list" else TemplateDetailSerializer

    @extend_schema(responses=TemplateCategorySerializer(many=True))
    @action(detail=False, methods=["get"], url_path="categories", url_name="categories")
    def categories(self, request):
        categories = (
            Category.objects.filter(
                templates__status=Template.Status.PUBLISHED,
                templates__versions__published_at__isnull=False,
            )
            .distinct()
            .order_by("sort_order", "label")
        )
        return Response(TemplateCategorySerializer(categories, many=True).data)
