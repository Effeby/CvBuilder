from django.contrib import admin

from .models import CV


@admin.register(CV)
class CVAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "template_version", "source", "updated_at", "deleted_at")
    list_filter = ("source",)
    search_fields = ("title", "user__email")
    readonly_fields = ("id", "content_hash", "revision", "created_at", "updated_at")
    raw_id_fields = ("user",)
