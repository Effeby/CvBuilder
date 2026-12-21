from io import BytesIO
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfReader
from rest_framework.test import APITestCase

from apps.catalog.models import Template, TemplateVersion
from apps.cvs.sections import validate_data
from apps.cvs.services import create_cv

from .engine import RenderError, render_cv_html
from .pdf import PdfError, render_cv_pdf
from .sample import SAMPLE_DATA
from .validators import validate_template_source

SCHEMA = {
    "primary_color": {"type": "color"},
    "font": {"type": "choice", "choices": ["Inter", "Lato"]},
    "font_size": {"type": "number", "min": 9, "max": 13},
    "section_order": {"type": "sections", "choices": ["summary", "experiences"]},
    "hidden_sections": {"type": "sections", "choices": ["summary", "experiences"]},
}
DEFAULTS = {"primary_color": "#1F4E79", "font": "Inter", "font_size": 11}
HTML = (
    "<h1>{{ data.basics.name }}</h1>"
    '<a href="{{ data.basics.website|safe_url }}">site</a>'
    "{% for s in sections %}<section id=\"{{ s }}\">{{ labels[s] }}</section>{% endfor %}"
)


def make_version(html=HTML, css="body{color:var(--primary-color)}", **extra):
    template = Template.objects.create(
        slug=f"render-{Template.objects.count()}",
        name="Modèle de test",
        status=Template.Status.PUBLISHED,
    )
    return TemplateVersion.objects.create(
        template=template,
        version=1,
        html_source=html,
        css_source=css,
        settings_schema=SCHEMA,
        default_settings=DEFAULTS,
        published_at=timezone.now(),
        **extra,
    )


def make_cv(version, data=None, settings=None):
    user_model = get_user_model()
    user = user_model.objects.create_user(
        f"render{user_model.objects.count()}@example.com",
        "S3cretPass!x",
    )
    return create_cv(
        user=user,
        title="Mon CV",
        template_version=version,
        data=data or {},
        settings=settings,
    )


class EngineSecurityTests(TestCase):
    def test_user_data_is_escaped(self):
        cv = make_cv(
            make_version(),
            data={"basics": {"name": '<script>alert(1)</script><img src=x onerror=alert(1)>'}},
        )
        html = render_cv_html(cv)
        self.assertNotIn("<script>alert(1)", html)
        self.assertNotIn("<img src=x", html)
        self.assertIn("&lt;script&gt;", html)

    def test_dangerous_links_are_neutralised(self):
        cv = make_cv(
            make_version(),
            data={"basics": {"name": "A", "website": "javascript:alert(1)"}},
        )
        self.assertNotIn("javascript:", render_cv_html(cv))

    def test_sandbox_blocks_python_introspection(self):
        cv = make_cv(make_version(html="{{ ''.__class__.__mro__ }}"))
        with self.assertRaises(RenderError):
            render_cv_html(cv)

    def test_invalid_settings_fall_back_to_defaults(self):
        cv = make_cv(make_version())
        cv.settings = {"primary_color": "red;}</style><script>x</script>", "evil": 1}
        html = render_cv_html(cv)
        self.assertIn("--primary-color:#1F4E79;", html)
        self.assertNotIn("<script>x", html)

    def test_css_variables_and_csp_are_present(self):
        html = render_cv_html(make_cv(make_version()))
        self.assertIn("--primary-color:#1F4E79;", html)
        self.assertIn('--font:"Inter";', html)
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("default-src 'none'", html)

    def test_style_breakout_is_rejected(self):
        cv = make_cv(make_version(css="body{} </style><script>alert(1)</script>"))
        with self.assertRaises(RenderError):
            render_cv_html(cv)

    def test_sections_order_hidden_and_empty(self):
        version = make_version()
        data = {"summary": "x", "experiences": [{"id": "1", "role": "r"}]}
        cv = make_cv(
            version,
            data=data,
            settings={**DEFAULTS, "section_order": ["experiences"], "hidden_sections": []},
        )
        html = render_cv_html(cv)
        self.assertLess(html.index('id="experiences"'), html.index('id="summary"'))

        hidden_cv = make_cv(version, data=data, settings={**DEFAULTS, "hidden_sections": ["summary"]})
        self.assertNotIn('id="summary"', render_cv_html(hidden_cv))

        empty_cv = make_cv(version, data={"summary": "x"})
        self.assertNotIn('id="experiences"', render_cv_html(empty_cv))


class TemplateValidatorTests(TestCase):
    def assert_invalid(self, html="<p>ok</p>", css="p{}"):
        with self.assertRaises(ValidationError):
            validate_template_source(html, css)

    def test_rejects_dangerous_html(self):
        self.assert_invalid(html="<script>1</script>")
        self.assert_invalid(html="<iframe src='data:text/html,x'></iframe>")
        self.assert_invalid(html='<p onclick="x()">a</p>')
        self.assert_invalid(html='<a href="javascript:alert(1)">a</a>')
        self.assert_invalid(html='<img src="https://evil.example/x.png">')
        self.assert_invalid(html='<a href="https://evil.example">a</a>')
        self.assert_invalid(html='<a href="{{ data.basics.website }}">a</a>')
        self.assert_invalid(html='<p style="background:url(https://evil.example/x)">a</p>')
        self.assert_invalid(html="{% for %}")

    def test_rejects_dangerous_css(self):
        self.assert_invalid(css='@import url("https://evil.example/x.css");')
        self.assert_invalid(css="p{background:url(https://evil.example/x.png)}")
        self.assert_invalid(css="</style><script>")

    def test_accepts_safe_template(self):
        validate_template_source(
            '<a href="{{ data.basics.website|safe_url }}">x</a>'
            '<img src="data:image/png;base64,AAAA">',
            "@font-face{src:url(data:font/woff2;base64,AAAA)} p{color:#000}",
        )

    def test_invalid_template_cannot_be_published(self):
        version = make_version()
        invalid = TemplateVersion(
            template=version.template,
            version=2,
            html_source="<script>1</script>",
            settings_schema=SCHEMA,
            default_settings=DEFAULTS,
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()


class _Counter(BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


class PdfTests(TestCase):
    def test_pdf_is_generated(self):
        version = make_version()
        pdf = render_cv_pdf(make_cv(version, data={"basics": {"name": "Awa"}}))
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_classique_preview_pdf_paints_header_background(self):
        response = self.client.get("/modeles/preview/classique/?pdf=1")
        self.assertEqual(response.status_code, 200)
        page = PdfReader(BytesIO(response.content)).pages[0]
        content = page.get_contents().get_data().decode("latin-1")
        # The theme's #1F4E79 header must be painted as a filled PDF rectangle.
        painted_rectangles = re.findall(
            r"([\d.]+)\s+([\d.]+)\s+([\d.]+)\s+rg\s+n\s+"
            r"([\d.\-]+)\s+([\d.\-]+)\s+([\d.]+)\s+([\d.]+)\s+re\s+f\*",
            content,
        )
        self.assertTrue(
            any(
                tuple(map(float, rectangle[:3])) != (1.0, 1.0, 1.0)
                and float(rectangle[5]) > 400
                and float(rectangle[6]) > 50
                for rectangle in painted_rectangles
            ),
            "The Classique header should contain a filled rectangle in its primary color.",
        )

    def test_pdf_embeds_valid_data_uri_image(self):
        image = (
            "data:image/png;base64,"
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAX+XDSwAAAABJRU5ErkJggg=="
        )
        version = make_version(html=f'<h1>Test</h1><img src="{image}" width="1" height="1">')
        pdf = render_cv_pdf(make_cv(version))
        page = PdfReader(BytesIO(pdf)).pages[0]
        resources = page["/Resources"].get_object()
        images = resources["/XObject"].get_object()
        self.assertTrue(
            any(image.get_object().get("/Subtype") == "/Image" for image in images.values())
        )

    def test_malformed_pdf_output_becomes_pdf_error(self):
        def write_invalid_pdf(src, dest, encoding, link_callback):
            dest.write(b"%PDF-1.4 invalid")
            return SimpleNamespace(err=0)

        with mock.patch("apps.rendering.pdf.pisa.CreatePDF", side_effect=write_invalid_pdf):
            with self.assertRaises(PdfError):
                render_cv_pdf(make_cv(make_version()))

    @override_settings(CV_MAX_PDF_PAGES=0)
    def test_page_cap(self):
        with self.assertRaises(PdfError):
            render_cv_pdf(make_cv(make_version()))

    def test_external_resources_are_stripped_before_pdf_render(self):
        server = HTTPServer(("127.0.0.1", 0), _Counter)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _Counter.hits = 0
        url = f"http://127.0.0.1:{server.server_port}"
        version = make_version(
            html=f'<h1>Test</h1><img src="{url}/image.png">'
            f'<link rel="stylesheet" href="{url}/style.css">',
            css=f"p{{background:url({url}/background.png)}}",
        )
        try:
            pdf = render_cv_pdf(make_cv(version))
        finally:
            server.shutdown()
            server.server_close()
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertEqual(_Counter.hits, 0)


class SeedTemplatesTests(TestCase):
    def test_sample_data_is_valid(self):
        self.assertEqual(set(validate_data(SAMPLE_DATA)), set(SAMPLE_DATA))

    def test_seeded_templates_validate_render_and_export(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_demo", verbosity=0)
        self.assertEqual(TemplateVersion.objects.count(), 5)
        for version in TemplateVersion.objects.all():
            with self.subTest(template=version.template.slug):
                cv = make_cv(version, data=validate_data(SAMPLE_DATA))
                rendered = render_cv_html(cv)
                self.assertIn("Prénom", rendered)
                self.assertIn("Nom", rendered)
                self.assertIn("2022", rendered)
                self.assertIn("cv-page-frame", rendered)
                if version.template.slug == "moderne":
                    self.assertIn("page-background", rendered)
                    self.assertIn("position: fixed", version.css_source)
                self.assertTrue(render_cv_pdf(cv).startswith(b"%PDF"))

    def test_modern_template_renders_all_personal_fields(self):
        call_command("seed_demo", verbosity=0)
        version = Template.objects.get(slug="moderne").latest_version()
        data = validate_data({
            **SAMPLE_DATA,
            "basics": {
                **SAMPLE_DATA["basics"],
                "birth_date": "1998-05",
                "nationality": "Ivoirienne",
                "civil_status": "Célibataire",
                "driving_license": "B",
                "website": "https://example.com",
                "linkedin": "https://linkedin.com/in/example",
            },
        })
        rendered = render_cv_html(make_cv(version, data=data))
        for value in ("1998-05", "Ivoirienne", "Célibataire", "Permis", "B", "example.com", "linkedin.com"):
            self.assertIn(value, rendered)

    def test_moderne_multi_page_pdf_and_fixed_background(self):
        call_command("seed_demo", verbosity=0)
        version = Template.objects.get(slug="moderne").latest_version()
        data = validate_data({
            **SAMPLE_DATA,
            "experiences": [
                {
                    "role": f"Expérience {index}",
                    "company": "Entreprise",
                    "location": "Abidjan",
                    "start": "2020",
                    "end": "2024",
                    "current": False,
                    "bullets": [f"Responsabilité importante {index}"] * 3,
                }
                for index in range(1, 15)
            ],
        })
        cv = make_cv(version, data=data)
        pdf = render_cv_pdf(cv)
        self.assertGreater(len(PdfReader(BytesIO(pdf)).pages), 1)
        self.assertIn("position: fixed", version.css_source)


class TemplateAdminPreviewTests(TestCase):
    def setUp(self):
        admin_user = get_user_model().objects.create_superuser("admin-preview@example.com", "S3cretPass!x")
        self.client.force_login(admin_user)
        self.version = make_version()
        self.url = reverse("admin:catalog_templateversion_preview", args=[self.version.pk])

    def test_html_preview_is_sandboxed_and_not_cached(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("Prénom Nom", response.content.decode())

    def test_pdf_example_uses_current_pdf_renderer(self):
        response = self.client.get(self.url, {"pdf": "1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))


class PreviewEndpointTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.version = make_version()
        self.user = get_user_model().objects.create_user("preview@example.com", "S3cretPass!x")
        self.other = get_user_model().objects.create_user("other-preview@example.com", "S3cretPass!x")
        self.client.force_authenticate(self.user)
        response = self.client.post(
            "/api/v1/cvs/",
            {
                "title": "Mon CV",
                "template_id": str(self.version.template_id),
                "data": {"basics": {"name": "Awa"}},
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201)
        self.cv_id = response.data["id"]

    def test_preview_returns_html_without_public_caching(self):
        response = self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("Awa", response.data["html"])
        self.assertEqual(response.data["revision"], 1)
        self.assertEqual(response["Cache-Control"], "private, no-store")

    def test_preview_cache_expires_when_cv_changes(self):
        with mock.patch("apps.cvs.views.render_cv_html", wraps=render_cv_html) as renderer:
            self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
            self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
            self.assertEqual(renderer.call_count, 1)
            self.client.put(
                f"/api/v1/cvs/{self.cv_id}/sections/summary/",
                {"revision": 1, "value": "Bonjour"},
                format="json",
            )
            self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
            self.assertEqual(renderer.call_count, 2)

    def test_title_change_invalidates_cached_preview(self):
        first = self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
        self.assertIn("<title>Mon CV</title>", first.data["html"])
        response = self.client.patch(
            f"/api/v1/cvs/{self.cv_id}/",
            {"revision": 1, "title": "CV mis à jour"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        updated = self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
        self.assertIn("<title>CV mis à jour</title>", updated.data["html"])

    def test_preview_of_another_users_cv_is_not_found(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/").status_code, 404)

    def test_broken_template_returns_safe_service_error(self):
        TemplateVersion.objects.filter(pk=self.version.pk).update(html_source="{{ ''.__class__ }}")
        cache.clear()
        response = self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("__class__", str(response.data))

    def test_pdf_endpoint_returns_pdf(self):
        response = self.client.get(f"/api/v1/cvs/{self.cv_id}/pdf/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))

    def test_preview_rate_limit(self):
        cache.clear()
        with mock.patch(
            "apps.cvs.throttles.PreviewRateThrottle.THROTTLE_RATES",
            {"preview": "2/min", "user": "120/min"},
            create=True,
        ):
            statuses = [
                self.client.get(f"/api/v1/cvs/{self.cv_id}/preview/").status_code
                for _ in range(4)
            ]
        self.assertEqual(statuses[:2], [200, 200])
        self.assertIn(429, statuses)
