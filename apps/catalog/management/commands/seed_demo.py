import json
from io import BytesIO
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone
from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont

from apps.catalog.models import Category, Template, TemplateVersion

SEED_DIR = Path(__file__).resolve().parent.parent.parent / "seed_templates"
SECTIONS = ["summary", "experiences", "education", "skills", "languages", "certifications", "projects"]

SCHEMA = {
    "primary_color": {"type": "color", "label": "Couleur principale"},
    "font": {"type": "choice", "choices": ["Inter", "Lato", "Merriweather"], "label": "Police"},
    "font_size": {"type": "number", "min": 9, "max": 13, "label": "Taille du texte"},
    "section_order": {"type": "sections", "choices": SECTIONS, "label": "Ordre des sections"},
    "hidden_sections": {"type": "sections", "choices": SECTIONS, "label": "Sections masquées"},
}

TEMPLATES = [
    {
        "slug": "classique",
        "name": "Classique",
        "sort_order": 1,
        "category": "classique",
        "description": "Sobre et lisible, avec un bandeau de couleur en en-tête.",
        "settings": {"primary_color": "#1F3A5F", "font": "Inter", "font_size": 11},
    },
    {
        "slug": "moderne",
        "name": "Moderne",
        "sort_order": 2,
        "category": "moderne",
        "description": "Titres affirmés, compétences en étiquettes, une seule colonne.",
        "settings": {"primary_color": "#0F766E", "font": "Lato", "font_size": 10.5},
    },
    {
        "slug": "minimaliste",
        "name": "Minimaliste",
        "sort_order": 3,
        "category": "minimaliste",
        "description": "Une mise en page épurée, idéale pour les profils sobres et actuels.",
        "settings": {"primary_color": "#222222", "font": "Merriweather", "font_size": 10},
    },
    {
        "slug": "professionnel",
        "name": "Professionnel",
        "sort_order": 4,
        "category": "professionnel",
        "description": "Structuré et rassurant, avec une identité forte pour les métiers exigeants.",
        "settings": {"primary_color": "#2563EB", "font": "Inter", "font_size": 10.5},
    },
    {
        "slug": "creatif",
        "name": "Créatif",
        "sort_order": 5,
        "category": "creatif",
        "description": "Une présentation dynamique pour les designers et les métiers créatifs.",
        "settings": {"primary_color": "#C2410C", "font": "Lato", "font_size": 10.5},
    },
]


class Command(BaseCommand):
    help = "Crée ou met à jour les modèles de démonstration."

    def handle(self, *args, **options):
        categories = [
            ("classique", "Classique", 1),
            ("moderne", "Moderne", 2),
            ("minimaliste", "Minimaliste", 3),
            ("professionnel", "Professionnel", 4),
            ("creatif", "Créatif", 5),
        ]
        category_objects = {}
        for slug, label, sort_order in categories:
            category_objects[slug], _ = Category.objects.update_or_create(
                slug=slug,
                defaults={"label": label, "sort_order": sort_order},
            )
        for spec in TEMPLATES:
            template, _ = Template.objects.update_or_create(
                slug=spec["slug"],
                defaults={
                    "name": spec["name"],
                    "description": spec["description"],
                    "category": spec["category"],
                    "sort_order": spec["sort_order"],
                    "status": Template.Status.PUBLISHED,
                },
            )
            template.tags.set([category_objects[spec["category"]]])
            html = (SEED_DIR / f"{spec['slug']}.html").read_text(encoding="utf-8")
            css = (SEED_DIR / f"{spec['slug']}.css").read_text(encoding="utf-8")
            defaults = {
                **spec["settings"],
                "section_order": SECTIONS,
                "hidden_sections": [],
            }
            latest = template.versions.filter(published_at__isnull=False).order_by("-version").first()
            unchanged = latest and (
                (latest.html_source, latest.css_source) == (html, css)
                and json.dumps(latest.settings_schema, sort_keys=True) == json.dumps(SCHEMA, sort_keys=True)
                and json.dumps(latest.default_settings, sort_keys=True) == json.dumps(defaults, sort_keys=True)
            )
            if unchanged:
                version = latest
                self.stdout.write(f"{spec['name']} : à jour (v{latest.version}).")
            else:
                number = (template.versions.aggregate(max_version=Max("version"))["max_version"] or 0) + 1
                version = TemplateVersion(
                    template=template,
                    version=number,
                    html_source=html,
                    css_source=css,
                    settings_schema=SCHEMA,
                    default_settings=defaults,
                    published_at=timezone.now(),
                )
                version.full_clean()
                version.save()
                self.stdout.write(self.style.SUCCESS(f"{spec['name']} : version {number} publiée."))

            png_bytes = self._thumbnail(spec)
            template.thumbnail.save(
                f"{spec['slug']}-thumbnail.png",
                ContentFile(png_bytes),
                save=True,
            )

    @staticmethod
    def _thumbnail(spec):
        width, height = 460, 620
        image = Image.new("RGB", (width, height), "#F8FAFC")
        draw = ImageDraw.Draw(image)
        color = spec["settings"]["primary_color"]
        slug = spec["slug"]

        def font(size, bold=False):
            candidates = [
                "arialbd.ttf" if bold else "arial.ttf",
                "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
            ]
            for name in candidates:
                try:
                    return ImageFont.truetype(name, size)
                except OSError:
                    continue
            return ImageFont.load_default()

        if slug == "professionnel":
            draw.rectangle((0, 0, 122, height), fill="#172033")
            draw.rectangle((122, 0, width, 104), fill=color)
        elif slug == "creatif":
            draw.rectangle((0, 0, 150, height), fill=color)
        elif slug == "minimaliste":
            draw.rectangle((42, 42, width - 42, 46), fill=color)
        else:
            draw.rectangle((42, 42, width - 42, 145), fill=color)

        if slug in {"professionnel", "creatif"}:
            left = 168 if slug == "professionnel" else 168
            top = 34
        else:
            left, top = 72, 68

        name_y = 48 if slug not in {"professionnel", "creatif"} else 28
        name_color = "#FFFFFF" if slug in {"professionnel", "creatif"} else "#1F2937"
        if slug == "creatif":
            name_y = 178
            name_color = "#FFFFFF"
        draw.text((left, name_y), "PRÉNOM NOM", fill=name_color, font=font(24, True))
        role_y = name_y + 34
        draw.text((left, role_y), "Titre professionnel", fill="#DDE8FF" if slug in {"professionnel", "creatif"} else color, font=font(14))

        content_left = 168 if slug in {"professionnel", "creatif"} else 42
        content_top = 178 if slug not in {"professionnel", "creatif"} else 124

        for index, title in enumerate(["EXPÉRIENCE", "FORMATION", "COMPÉTENCES"]):
            y = content_top + index * 132
            draw.text((content_left, y), title, fill=color, font=font(15, True))
            draw.line((content_left, y + 24, width - 42, y + 24), fill="#CBD5E1", width=2)
            for line in range(3):
                draw.rectangle(
                    (content_left, y + 38 + line * 22, width - 82 - line * 18, y + 42 + line * 22),
                    fill="#C7D2E0",
                )

        if slug == "creatif":
            draw.ellipse((18, 38, 132, 152), fill="#FFFFFF")
            draw.text((34, 58), "PHOTO", fill=color, font=font(14, True))
        elif slug == "professionnel":
            draw.ellipse((18, 24, 104, 110), fill="#FFFFFF")
            draw.text((34, 44), "PHOTO", fill=color, font=font(12, True))
        elif slug == "classique":
            draw.rectangle((330, 68, 400, 138), fill="#FFFFFF")
        elif slug == "moderne":
            draw.rectangle((330, 68, 400, 138), fill="#E8F3F1")

        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
