import json
from io import BytesIO
from pathlib import Path

from django.core.management.base import BaseCommand
from django.db.models import Max
from django.utils import timezone
from django.core.files.base import ContentFile
from PIL import Image, ImageDraw, ImageFont

from apps.catalog.models import Category, Template, TemplateVersion
from apps.cvs.models import CV
from apps.cvs.services import compute_hash

SEED_DIR = Path(__file__).resolve().parent.parent.parent / "seed_templates"
SECTIONS = ["summary", "experiences", "education", "skills", "languages", "certifications", "projects"]

SCHEMA = {
    "primary_color": {"type": "color", "label": "Couleur principale"},
    "font": {"type": "choice", "choices": ["Inter", "Lato", "Merriweather"], "label": "Police"},
    "font_size": {"type": "number", "min": 9, "max": 13, "label": "Taille du texte"},
    "section_order": {"type": "sections", "choices": SECTIONS, "label": "Ordre des sections"},
    "hidden_sections": {"type": "sections", "choices": SECTIONS, "label": "Sections masquées"},
}

ORDER_STANDARD = ["summary", "skills", "experiences", "education", "languages", "certifications", "projects"]
ORDER_MODERNE = ["summary", "experiences", "skills", "education", "languages", "projects", "certifications"]

TEMPLATES = [
    {
        "slug": "classique",
        "name": "Classique",
        "sort_order": 1,
        "category": "classique",
        "description": "Nom centré, double filet et titres en gras : le CV sobre et lisible, sur une colonne.",
        "settings": {"primary_color": "#111111", "font": "Merriweather", "font_size": 10.5, "section_order": ORDER_STANDARD},
    },
    {
        "slug": "moderne",
        "name": "Moderne",
        "sort_order": 2,
        "category": "moderne",
        "description": "Bandeau de contact avec icônes, deux colonnes et frise verticale pour la formation et les compétences.",
        "settings": {"primary_color": "#3D3D3D", "font": "Inter", "font_size": 10, "section_order": ORDER_MODERNE},
    },
    {
        "slug": "minimaliste",
        "name": "Minimaliste",
        "sort_order": 3,
        "category": "minimaliste",
        "description": "Titres de section prolongés d'un filet, dates alignées dans la marge gauche.",
        "settings": {"primary_color": "#000000", "font": "Merriweather", "font_size": 10, "section_order": ORDER_STANDARD},
    },
    {
        "slug": "professionnel",
        "name": "Professionnel",
        "sort_order": 4,
        "category": "professionnel",
        "description": "Photo et coordonnées à icônes en en-tête, dates en colonne : structuré pour les métiers exigeants.",
        "settings": {"primary_color": "#111111", "font": "Merriweather", "font_size": 10, "section_order": ORDER_STANDARD},
    },
    {
        "slug": "creatif",
        "name": "Créatif",
        "sort_order": 5,
        "category": "creatif",
        "description": "Nom en deux couleurs, bandeau noir et filets de couleur : une touche d'audace, une seule colonne.",
        "settings": {"primary_color": "#E5A400", "font": "Inter", "font_size": 10, "section_order": ORDER_STANDARD},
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
                "hidden_sections": [],
                **spec["settings"],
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

            cvs_to_migrate = CV.objects.filter(template_version__template=template).exclude(template_version=version)
            for cv in cvs_to_migrate:
                cv.template_version = version
                cv.content_hash = compute_hash(
                    cv.data,
                    cv.settings,
                    version.pk,
                    cv.language,
                    cv.title,
                )
            if cvs_to_migrate:
                CV.objects.bulk_update(cvs_to_migrate, ["template_version", "content_hash"])

            png_bytes = self._thumbnail(spec)
            template.thumbnail.save(
                f"{spec['slug']}-thumbnail.png",
                ContentFile(png_bytes),
                save=True,
            )

    @staticmethod
    def _thumbnail(spec):
        width, height = 460, 620
        image = Image.new("RGB", (width, height), "#FFFFFF")
        draw = ImageDraw.Draw(image)
        color = spec["settings"]["primary_color"]
        slug = spec["slug"]
        ink, grey, soft = "#111111", "#8A8F98", "#D5D9DF"
        serif = slug in {"classique", "minimaliste", "professionnel"}

        def font(size, bold=False):
            if serif:
                names = ["DejaVuSerif-Bold.ttf" if bold else "DejaVuSerif.ttf", "timesbd.ttf" if bold else "times.ttf"]
            else:
                names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf", "arialbd.ttf" if bold else "arial.ttf"]
            for name in names:
                try:
                    return ImageFont.truetype(name, size)
                except OSError:
                    continue
            return ImageFont.load_default()

        def lines(x, y, count, right, step=16, thick=5):
            for i in range(count):
                draw.rectangle((x, y + i * step, right - (i % 3) * 36, y + i * step + thick), fill=soft)

        def centered(text, y, fnt, fill):
            w = draw.textlength(text, font=fnt)
            draw.text(((width - w) / 2, y), text, fill=fill, font=fnt)

        left, right = 40, width - 40
        if slug == "classique":
            centered("PRÉNOM NOM", 34, font(26, True), ink)
            centered("Titre du CV", 72, font(14), grey)
            draw.rectangle((left, 102, right, 106), fill=color)
            draw.rectangle((left, 109, right, 110), fill=color)
            y = 134
            for title in ["Profil", "Compétences", "Expérience", "Formation"]:
                draw.text((left, y), title, fill=ink, font=font(15, True))
                lines(left, y + 28, 3, right)
                y += 112
        elif slug == "minimaliste":
            centered("PRÉNOM NOM", 30, font(26, True), ink)
            centered("Titre du CV", 68, font(14), grey)
            y = 126
            for title in ["PROFIL", "EXPÉRIENCE", "FORMATION", "LANGUES"]:
                draw.text((left, y), title, fill=ink, font=font(14, True))
                tw = draw.textlength(title, font=font(14, True))
                draw.line((left + tw + 10, y + 18, right, y + 18), fill=color, width=2)
                draw.rectangle((left, y + 34, left + 52, y + 38), fill=grey)
                lines(left + 80, y + 34, 3, right)
                y += 112
        elif slug == "professionnel":
            draw.rectangle((left, 34, left + 92, 126), fill=soft)
            draw.text((left + 118, 38), "PRÉNOM NOM", fill=ink, font=font(22, True))
            draw.text((left + 118, 72), "Titre du CV", fill=grey, font=font(13))
            for i in range(3):
                draw.ellipse((left + 118, 100 + i * 16, left + 126, 108 + i * 16), fill=ink)
                draw.rectangle((left + 138, 102 + i * 16, left + 260, 106 + i * 16), fill=soft)
            y = 152
            for title in ["Profil", "Expérience", "Formation", "Langues"]:
                draw.text((left, y), title, fill=ink, font=font(14, True))
                draw.line((left, y + 22, right, y + 22), fill=color, width=2)
                draw.rectangle((left + 12, y + 34, left + 70, y + 38), fill=grey)
                lines(left + 96, y + 34, 3, right)
                y += 112
        elif slug == "moderne":
            draw.text((left, 32), "Prénom Nom", fill=ink, font=font(25, True))
            draw.text((left, 70), "TITRE DU CV", fill=grey, font=font(11, True))
            lines(left, 94, 2, 320)
            draw.rectangle((left + 310, 30, right, 118), fill=soft)
            draw.rectangle((left, 134, right, 190), fill=color)
            for i in range(3):
                draw.ellipse((left + 12, 144 + i * 14, left + 20, 152 + i * 14), fill="#FFFFFF")
                draw.rectangle((left + 36, 146 + i * 14, left + 150, 150 + i * 14), fill="#FFFFFF")
            split = 268
            draw.line((split, 214, split, 570), fill="#3D3D3D", width=2)
            for title, x, y in [("EXPÉRIENCE", left, 212), ("INTÉRÊTS", left, 420), ("COMPÉTENCES", split + 16, 212), ("FORMATION", split + 16, 348), ("LANGUES", split + 16, 470)]:
                draw.text((x, y), title, fill=ink, font=font(13, True))
                if x > left:
                    draw.rectangle((split - 5, y + 2, split + 5, y + 12), fill="#3D3D3D")
                lines(x, y + 26, 4 if x == left else 3, split - 20 if x == left else right)
        else:
            draw.text((left, 30), "PRÉNOM", fill=ink, font=font(26, True))
            pw = draw.textlength("PRÉNOM ", font=font(26, True))
            draw.text((left + pw, 30), "NOM", fill=color, font=font(26, True))
            draw.text((left, 68), "Titre du CV", fill=grey, font=font(15))
            draw.rectangle((left, 104, right, 124), fill="#000000")
            draw.rectangle((left + 8, 112, left + 280, 116), fill="#FFFFFF")
            y = 140
            for title in ["Profil", "Expérience", "Formation", "Langues"]:
                draw.text((left, y), title, fill=ink, font=font(15))
                draw.line((left, y + 24, right, y + 24), fill=color, width=2)
                lines(left, y + 36, 3, right)
                y += 112

        output = BytesIO()
        image.save(output, format="PNG", optimize=True)
        return output.getvalue()
