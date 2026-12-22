import json
from importlib import import_module
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.catalog.models import Category, Template, TemplateVersion


@override_settings(SECURE_SSL_REDIRECT=False)
class SyncTemplatesTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name) / "cv_templates"
        self.layouts = self.root / "_layouts"
        self.layouts.mkdir(parents=True)
        (self.root / "_base.css").write_text("@page { size: A4; }", encoding="utf-8")
        (self.layouts / "single-column.html").write_text("<main>{{ data.basics.name }}</main>", encoding="utf-8")
        (self.layouts / "single-column.css").write_text("", encoding="utf-8")
        self.folder = self.root / "test-template"
        self.folder.mkdir()
        (self.folder / "meta.json").write_text(json.dumps({
            "layout": "single-column", "tags": ["test"], "is_premium": False,
            "has_photo": False, "formats": ["pdf"], "sort_order": 1, "name": "Test", "description": "Test model",
            "slug": "test-template",
        }), encoding="utf-8")
        schema = {"primary_color": {"type": "color", "palette": ["#222222", "#333333", "#444444", "#555555"]}}
        (self.folder / "settings_schema.json").write_text(json.dumps(schema), encoding="utf-8")
        (self.folder / "default_settings.json").write_text(json.dumps({"primary_color": "#222222"}), encoding="utf-8")
        (self.folder / "theme.css").write_text("body { color: #222; }", encoding="utf-8")
        with patch("apps.catalog.management.commands.sync_templates.TEMPLATES_DIR", self.root):
            call_command("sync_templates", verbosity=0)
        self.user = get_user_model().objects.create_user(email="catalog@example.test", password="passphrase123")

    def test_two_syncs_create_only_one_version(self):
        with patch("apps.catalog.management.commands.sync_templates.TEMPLATES_DIR", self.root):
            call_command("sync_templates", verbosity=0)
        template = Template.objects.get(slug="test-template")
        self.assertEqual(template.versions.count(), 1)

    def test_theme_change_creates_version_without_changing_previous(self):
        template = Template.objects.get(slug="test-template")
        original = template.versions.get(version=1)
        original_css = original.css_source
        (self.folder / "theme.css").write_text("body { color: #333; }", encoding="utf-8")
        with patch("apps.catalog.management.commands.sync_templates.TEMPLATES_DIR", self.root):
            call_command("sync_templates", verbosity=0)
        self.assertEqual(template.versions.count(), 2)
        original.refresh_from_db()
        self.assertEqual(original.css_source, original_css)
        latest = template.versions.get(version=2)
        self.assertIn("#333", latest.css_source)

    def test_published_version_cannot_be_modified(self):
        version = Template.objects.get(slug="test-template").versions.get(version=1)
        previous_html = version.html_source
        version.html_source = "<p>changed</p>"
        with self.assertRaises(ValidationError):
            version.save()
        version.refresh_from_db()
        self.assertEqual(version.html_source, previous_html)

    def test_catalog_filter_and_enriched_fields(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.get("/api/v1/templates/?tag=test")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["tags"], ["test"])
        for field in ("is_premium", "has_photo", "export_formats", "colors", "thumbnail_url"):
            self.assertIn(field, payload[0])
        self.assertEqual(payload[0]["export_formats"], ["pdf"])
        self.assertEqual(payload[0]["colors"], ["#222222", "#333333", "#444444", "#555555"])
        self.assertIn("/media/templates/thumbnails/", payload[0]["thumbnail_url"])
        self.assertTrue(payload[0]["thumbnail_url"].endswith(".png"))
        self.assertEqual(client.get("/api/v1/templates/?tag=missing").json(), [])

    def test_categories_endpoint_lists_used_categories(self):
        client = APIClient()
        client.force_authenticate(user=self.user)
        response = client.get("/api/v1/templates/categories/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"slug": "test", "label": "Test"}])

    def test_legacy_category_migration_preserves_value_and_links_tag(self):
        template = Template.objects.create(slug="legacy", name="Legacy", category="legacy sector")
        migration = import_module(
            "apps.catalog.migrations.0002_category_template_export_formats_template_has_photo_and_more"
        )
        migration.copy_legacy_categories(django_apps, SimpleNamespace(connection=connection))
        template.refresh_from_db()
        self.assertEqual(template.category, "legacy sector")
        self.assertEqual(list(template.tags.values_list("slug", flat=True)), ["legacy-sector"])
