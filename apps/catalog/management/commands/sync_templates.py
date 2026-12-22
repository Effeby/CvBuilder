import json
import re
from io import BytesIO
from pathlib import Path

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from apps.catalog.models import Category, Template, TemplateVersion

TEMPLATES_DIR = Path(__file__).resolve().parents[4] / "cv_templates"
REQUIRED_META = {
    "layout", "tags", "is_premium", "has_photo", "formats", "sort_order", "name", "description", "slug",
}
HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CommandError(f"Cannot read {path}: {exc}") from exc


def _load_template(folder):
    meta_path = folder / "meta.json"
    meta = _json(meta_path)
    missing = REQUIRED_META - meta.keys()
    if missing:
        raise CommandError(f"{meta_path}: missing fields: {', '.join(sorted(missing))}")
    layout = meta["layout"]
    if not isinstance(layout, str) or Path(layout).name != layout:
        raise CommandError(f"{meta_path}: invalid layout.")
    layout_path = TEMPLATES_DIR / "_layouts" / f"{layout}.html"
    layout_css_path = TEMPLATES_DIR / "_layouts" / f"{layout}.css"
    theme_path = folder / "theme.css"
    for path in (layout_path, layout_css_path, theme_path, TEMPLATES_DIR / "_base.css"):
        if not path.is_file():
            raise CommandError(f"Required file is missing: {path}")
    html = layout_path.read_text(encoding="utf-8")
    css = "\n".join(
        path.read_text(encoding="utf-8") for path in (TEMPLATES_DIR / "_base.css", layout_css_path, theme_path)
    )
    schema = _json(folder / "settings_schema.json")
    defaults = _json(folder / "default_settings.json")
    if not isinstance(meta["tags"], list) or not all(isinstance(tag, str) and tag for tag in meta["tags"]):
        raise CommandError(f"{meta_path}: tags must be a list of non-empty category slugs.")
    if len(set(meta["tags"])) != len(meta["tags"]):
        raise CommandError(f"{meta_path}: tags cannot contain duplicates.")
    if not isinstance(meta["formats"], list) or not all(isinstance(item, str) and item for item in meta["formats"]):
        raise CommandError(f"{meta_path}: formats must be a list of non-empty strings.")
    if not isinstance(meta["is_premium"], bool) or not isinstance(meta["has_photo"], bool):
        raise CommandError(f"{meta_path}: is_premium and has_photo must be booleans.")
    palette = schema.get("primary_color", {}).get("palette")
    if (
        not isinstance(palette, list)
        or not 4 <= len(palette) <= 6
        or not all(isinstance(color, str) and HEX_COLOR.fullmatch(color) for color in palette)
        or defaults.get("primary_color") not in palette
    ):
        raise CommandError(f"{folder}: primary_color must have a 4-6 color hex palette containing its default.")
    return meta, html, css, schema, defaults


class Command(BaseCommand):
    help = "Synchronize versioned CV templates from cv_templates/."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Show planned changes without writing to the database.")

    def handle(self, *args, **options):
        folders = sorted(path for path in TEMPLATES_DIR.iterdir() if path.is_dir() and not path.name.startswith("_"))
        if not folders:
            raise CommandError(f"No templates found in {TEMPLATES_DIR}.")
        for folder in folders:
            meta, html, css, schema, defaults = _load_template(folder)
            if meta["slug"] != folder.name:
                raise CommandError(f"Template slug must match its folder name: {folder}.")
            latest = TemplateVersion.objects.filter(template__slug=meta["slug"]).order_by("-version").first()
            unchanged = latest and (
                latest.html_source == html
                and latest.css_source == css
                and latest.settings_schema == schema
                and latest.default_settings == defaults
            )
            template_exists = Template.objects.filter(slug=meta["slug"]).exists()
            version_number = (
                TemplateVersion.objects.filter(template__slug=meta["slug"])
                .aggregate(max_version=Max("version"))["max_version"] or 0
            ) + 1
            if options["dry_run"]:
                if unchanged:
                    self.stdout.write(f"{meta['name']} : inchangé (v{latest.version}).")
                else:
                    action = "mise à jour" if template_exists else "création"
                    self.stdout.write(f"{meta['name']} : {action} du modèle, version {version_number} à publier.")
                continue

            with transaction.atomic():
                categories = []
                for order, tag in enumerate(meta["tags"]):
                    category, _ = Category.objects.get_or_create(
                        slug=tag,
                        defaults={"label": tag.replace("-", " ").title(), "sort_order": order},
                    )
                    categories.append(category)
                template, _ = Template.objects.update_or_create(
                    slug=meta["slug"],
                    defaults={
                        "name": meta["name"],
                        "description": meta["description"],
                        "category": str(meta["tags"][0])[:40] if meta["tags"] else "",
                        "is_premium": meta["is_premium"],
                        "has_photo": meta["has_photo"],
                        "export_formats": meta["formats"],
                        "layout": meta["layout"],
                        "sort_order": meta["sort_order"],
                        "status": Template.Status.PUBLISHED,
                    },
                )
                template.tags.set(categories)
                if not options["dry_run"] and (
                    not template.thumbnail
                    or not template.thumbnail.storage.exists(template.thumbnail.name)
                ):
                    png = self._thumbnail(meta)
                    template.thumbnail.save(
                        f"{meta['slug']}-thumbnail.png",
                        ContentFile(png),
                        save=True,
                    )
                if unchanged:
                    self.stdout.write(f"{meta['name']} : inchangé (v{latest.version}).")
                    continue
                version = TemplateVersion(
                    template=template,
                    version=version_number,
                    html_source=html,
                    css_source=css,
                    settings_schema=schema,
                    default_settings=defaults,
                    published_at=timezone.now(),
                )
                version.full_clean()
                version.save()
                self.stdout.write(self.style.SUCCESS(f"{meta['name']} : version {version_number} publiée."))

    @staticmethod
    def _thumbnail(meta):
        width, height = 460, 620
        schema = _json(Path(TEMPLATES_DIR) / meta["slug"] / "settings_schema.json")
        palette = schema.get("primary_color", {}).get("palette", ["#2563EB"])
        color = palette[0] if palette else "#2563EB"
        image = Image.new("RGB", (width, height), "#FFFFFF")
        draw = ImageDraw.Draw(image)
        try:
            title_font = ImageFont.truetype("DejaVuSans-Bold.ttf", 24)
            text_font = ImageFont.truetype("DejaVuSans.ttf", 14)
        except OSError:
            title_font = ImageFont.load_default()
            text_font = title_font

        draw.rectangle((40, 38, width - 40, 44), fill=color)
        draw.text((40, 72), meta["name"].upper(), fill="#111827", font=title_font)
        draw.rectangle((40, 118, width - 40, 122), fill="#D5D9DF")
        y = 170
        for label in ("PROFIL", "EXPÉRIENCE", "FORMATION", "COMPÉTENCES"):
            draw.text((40, y), label, fill="#111827", font=text_font)
            draw.rectangle((40, y + 30, width - 40, y + 34), fill="#D5D9DF")
            draw.rectangle((40, y + 48, width - 40, y + 52), fill="#E5E7EB")
            y += 102

        output = BytesIO()
        image.save(output, format="PNG")
        return output.getvalue()
