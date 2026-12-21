import base64
import re
from io import BytesIO
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from pypdf import PdfWriter
from reportlab.pdfgen import canvas
from rest_framework.test import APIClient, APITestCase

from apps.accounts.models import EmailVerification
from apps.catalog.models import Template, TemplateVersion
from apps.cvs.models import CV

SCHEMA = {
    "primary_color": {"type": "color"},
    "font": {"type": "choice", "choices": ["Inter", "Lato"]},
    "font_size": {"type": "number", "min": 9, "max": 13},
}
DEFAULTS = {"primary_color": "#1F4E79", "font": "Inter", "font_size": 11}


class BaseTest(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user("a@example.com", "S3cretPass!x")
        self.other = User.objects.create_user("b@example.com", "S3cretPass!x")
        self.template = Template.objects.create(slug="classique", name="Classique", status="published")
        self.version = TemplateVersion.objects.create(
            template=self.template, version=1, html_source="<h1/>", settings_schema=SCHEMA,
            default_settings=DEFAULTS, published_at=timezone.now(),
        )
        self.client.force_authenticate(self.user)

    def create_cv(self, **extra):
        payload = {"title": "Mon CV", "template_id": str(self.template.pk), **extra}
        return self.client.post("/api/v1/cvs/", payload, format="json")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AuthTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_password_reset_request_and_confirm(self):
        user = get_user_model().objects.create_user(
            "reset@example.com",
            "OldPassword!x",
            is_active=True,
            is_email_verified=True,
        )
        request = self.client.post(
            "/api/v1/auth/password-reset/request/",
            {"email": "RESET@example.com"},
            format="json",
        )
        self.assertEqual(request.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)

        uid = urlsafe_base64_encode(force_bytes(user.pk))
        token = default_token_generator.make_token(user)
        confirm = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {"uid": uid, "token": token, "new_password": "NewPassword!x"},
            format="json",
        )
        self.assertEqual(confirm.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.check_password("NewPassword!x"))

    def test_register_login_me(self):
        r = self.client.post("/api/v1/auth/register/", {"email": "New@Example.com", "password": "S3cretPass!x"}, format="json")
        self.assertEqual(r.status_code, 201)
        user = get_user_model().objects.get(email="new@example.com")
        self.assertFalse(user.is_active)
        self.assertFalse(user.is_email_verified)

        r = self.client.post("/api/v1/auth/login/", {"email": "new@example.com", "password": "S3cretPass!x"}, format="json")
        self.assertEqual(r.status_code, 401)

        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        r = self.client.post(
            "/api/v1/auth/verify-email/",
            {"email": "new@example.com", "code": code},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(user.__class__.objects.get(pk=user.pk).is_active)
        self.assertTrue(user.__class__.objects.get(pk=user.pk).is_email_verified)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
        self.assertEqual(self.client.get("/api/v1/me/").data["email"], "new@example.com")
        self.assertEqual(
            self.client.post(
                "/api/v1/auth/verify-email/",
                {"email": "new@example.com", "code": code},
                format="json",
            ).status_code,
            400,
        )

    def test_expired_code_cannot_activate_account(self):
        self.client.post(
            "/api/v1/auth/register/",
            {"email": "expired@example.com", "password": "S3cretPass!x"},
            format="json",
        )
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group()
        EmailVerification.objects.filter(user__email="expired@example.com").update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )

        response = self.client.post(
            "/api/v1/auth/verify-email/",
            {"email": "expired@example.com", "code": code},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        user = get_user_model().objects.get(email="expired@example.com")
        self.assertFalse(user.is_active)
        self.assertFalse(user.is_email_verified)

    @patch("apps.accounts.services.secrets.randbelow", side_effect=[123456, 654321])
    def test_resending_code_invalidates_the_previous_code(self, _):
        self.client.post(
            "/api/v1/auth/register/",
            {"email": "resend@example.com", "password": "S3cretPass!x"},
            format="json",
        )
        response = self.client.post(
            "/api/v1/auth/resend-verification/",
            {"email": "resend@example.com"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)

        old_code_response = self.client.post(
            "/api/v1/auth/verify-email/",
            {"email": "resend@example.com", "code": "123456"},
            format="json",
        )
        new_code_response = self.client.post(
            "/api/v1/auth/verify-email/",
            {"email": "resend@example.com", "code": "654321"},
            format="json",
        )

        self.assertEqual(old_code_response.status_code, 400)
        self.assertEqual(new_code_response.status_code, 200)

    def test_weak_password_rejected(self):
        r = self.client.post("/api/v1/auth/register/", {"email": "x@example.com", "password": "123"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_requires_auth(self):
        self.assertEqual(APIClient().get("/api/v1/cvs/").status_code, 401)

    def test_authentication_pages_are_available(self):
        for path in ("/inscription/", "/connexion/", "/verification/", "/"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)


class CatalogTests(BaseTest):
    def test_list_and_detail(self):
        r = self.client.get("/api/v1/templates/")
        self.assertEqual(len(r.data), 1)
        d = self.client.get(f"/api/v1/templates/{self.template.pk}/").data
        self.assertEqual(d["default_settings"], DEFAULTS)

    def test_published_version_is_immutable(self):
        from django.core.exceptions import ValidationError
        self.version.html_source = "<h2/>"
        with self.assertRaises(ValidationError):
            self.version.save()


class CVTests(BaseTest):
    def test_photo_upload_delete_and_detail(self):
        cv = self.create_cv().data
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        photo = SimpleUploadedFile("portrait.png", png, content_type="image/png")
        response = self.client.post(
            f"/api/v1/cvs/{cv['id']}/photo/",
            {"photo": photo},
            format="multipart",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.data["photo_url"].startswith("http"))
        detail = self.client.get(f"/api/v1/cvs/{cv['id']}/")
        self.assertTrue(detail.data["photo_url"])
        self.assertEqual(detail.data["data"]["basics"]["photo_asset_id"], response.data["photo_asset_id"])

        deleted = self.client.delete(f"/api/v1/cvs/{cv['id']}/photo/")
        self.assertEqual(deleted.status_code, 200)
        detail = self.client.get(f"/api/v1/cvs/{cv['id']}/")
        self.assertIsNone(detail.data["photo_url"])

    def test_create_list_detail(self):
        r = self.create_cv(data={"basics": {"name": "Dylan"}})
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["settings"], DEFAULTS)
        self.assertEqual(self.client.get("/api/v1/cvs/").data["count"], 1)

    def test_saved_cv_can_be_renamed(self):
        cv = self.create_cv().data
        response = self.client.patch(
            f"/api/v1/cvs/{cv['id']}/",
            {"revision": cv["revision"], "title": "CV Développeur 2026"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["title"], "CV Développeur 2026")

    def test_create_unknown_template(self):
        r = self.client.post("/api/v1/cvs/", {"title": "x", "template_id": "7b0c6f0e-0000-4000-8000-000000000000"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_section_put_assigns_ids_and_bumps_revision(self):
        cv = self.create_cv().data
        r = self.client.put(
            f"/api/v1/cvs/{cv['id']}/sections/experiences/",
            {"revision": 1, "value": [{"role": "QA", "company": "SG", "start": "2022-03", "current": True}]},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["revision"], 2)
        self.assertTrue(r.data["data"]["experiences"][0]["id"])

    def test_revision_conflict(self):
        cv = self.create_cv().data
        url = f"/api/v1/cvs/{cv['id']}/sections/summary/"
        self.assertEqual(self.client.put(url, {"revision": 1, "value": "A"}, format="json").status_code, 200)
        self.assertEqual(self.client.put(url, {"revision": 1, "value": "B"}, format="json").status_code, 409)

    def test_invalid_section_data(self):
        cv = self.create_cv().data
        bad = self.client.put(f"/api/v1/cvs/{cv['id']}/sections/experiences/", {"revision": 1, "value": [{"company": "x"}]}, format="json")
        self.assertEqual(bad.status_code, 400)
        unknown = self.client.put(f"/api/v1/cvs/{cv['id']}/sections/hack/", {"revision": 1, "value": "x"}, format="json")
        self.assertEqual(unknown.status_code, 400)

    def test_extended_sections_and_basics_validate(self):
        cv = self.create_cv(data={
            "basics": {
                "name": "Awa Kone",
                "nationality": "Ivoirienne",
                "address": "Quartier 203",
                "postal_code": "001",
                "city": "Grand-Bassam",
                "birth_date": "1998",
            },
            "courses": [{"name": "Django avancé", "provider": "OpenClassrooms", "start": "2024"}],
            "interests": ["Robotique", "Gaming"],
        }).data
        self.assertEqual(cv["data"]["basics"]["nationality"], "Ivoirienne")
        self.assertEqual(cv["data"]["courses"][0]["id"] is not None, True)
        self.assertEqual(cv["data"]["interests"], ["Robotique", "Gaming"])

    def test_settings_validation(self):
        cv = self.create_cv().data
        url = f"/api/v1/cvs/{cv['id']}/"
        bad = self.client.patch(url, {"revision": 1, "settings": {"primary_color": "red; background:url(x)"}}, format="json")
        self.assertEqual(bad.status_code, 400)
        unknown = self.client.patch(url, {"revision": 1, "settings": {"evil": 1}}, format="json")
        self.assertEqual(unknown.status_code, 400)
        ok = self.client.patch(url, {"revision": 1, "settings": {"primary_color": "#112233"}}, format="json")
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["settings"]["primary_color"], "#112233")
        self.assertEqual(ok.data["settings"]["font"], "Inter")

    def test_other_user_gets_404(self):
        cv = self.create_cv().data
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(f"/api/v1/cvs/{cv['id']}/").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/v1/cvs/{cv['id']}/").status_code, 404)
        self.assertEqual(self.client.get("/api/v1/cvs/").data["count"], 0)

    def test_trash_restore_and_expiry(self):
        cv = self.create_cv().data
        url = f"/api/v1/cvs/{cv['id']}/"
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/cvs/").data["count"], 0)
        self.assertEqual(self.client.get("/api/v1/cvs/?trashed=true").data["count"], 1)
        self.assertEqual(self.client.post(url + "restore/").status_code, 200)
        self.assertEqual(self.client.get(url).status_code, 200)
        # une fois le délai dépassé, plus restaurable même si la purge n'a pas encore tourné
        self.client.delete(url)
        CV.objects.filter(pk=cv["id"]).update(purge_after=timezone.now() - timedelta(minutes=1))
        self.assertEqual(self.client.post(url + "restore/").status_code, 404)

    def test_duplicate_and_limit(self):
        cv = self.create_cv(data={"summary": "Bonjour"}).data
        r = self.client.post(f"/api/v1/cvs/{cv['id']}/duplicate/")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["data"]["summary"], "Bonjour")
        with self.settings(MAX_CVS_PER_USER=2):
            self.assertEqual(self.create_cv().status_code, 400)


def make_text_pdf(text, pages=1):
    output = BytesIO()
    document = canvas.Canvas(output)
    lines = text.splitlines()
    for page_number in range(pages):
        y = 780
        page_lines = lines if page_number == 0 else [f"Page {page_number + 1}"]
        for line in page_lines:
            if line:
                document.drawString(40, y, line)
            y -= 18
        document.showPage()
    document.save()
    return output.getvalue()


class CVImportTests(BaseTest):
    def setUp(self):
        super().setUp()
        cache.clear()

    def upload(self, content, name="resume.pdf"):
        return SimpleUploadedFile(name, content, content_type="application/pdf")

    def test_import_preview_extracts_reviewable_data_without_creating_cv(self):
        pdf = make_text_pdf(
            "Awa Kone\nProduct Designer\nawa@example.com\nhttps://example.com\n"
            "Profil\nDesigner produit avec une expérience en recherche utilisateur.\n"
            "Compétences\nFigma, Recherche utilisateur, Prototypage\n"
            "Expérience\nProduct Designer - Studio Exemple\n2022-03 - 2024-01\n"
            "Amélioration du parcours d’inscription."
        )

        response = self.client.post(
            "/api/v1/cvs/import/preview/",
            {"file": self.upload(pdf)},
            format="multipart",
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["data"]["basics"]["name"], "Awa Kone")
        self.assertEqual(response.data["data"]["basics"]["email"], "awa@example.com")
        self.assertEqual(response.data["data"]["basics"]["phone"], "")
        self.assertEqual(response.data["data"]["skills"][0]["items"][0], "Figma")
        self.assertEqual(response.data["data"]["experiences"][0]["company"], "Studio Exemple")
        self.assertIn("Designer produit", response.data["raw_text"])
        self.assertTrue(response.data["warnings"])
        self.assertEqual(CV.objects.filter(user=self.user).count(), 0)
        self.assertEqual(response["Cache-Control"], "private, no-store")

        created = self.client.post(
            "/api/v1/cvs/",
            {
                "title": "CV de Awa Kone",
                "template_id": str(self.template.pk),
                "source": "import",
                "data": response.data["data"],
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data["source"], "import")

    def test_import_preview_requires_authentication_and_pdf_signature(self):
        pdf = make_text_pdf("Awa Kone")
        anonymous = APIClient().post(
            "/api/v1/cvs/import/preview/",
            {"file": self.upload(pdf)},
            format="multipart",
        )
        self.assertEqual(anonymous.status_code, 401)

        invalid = self.client.post(
            "/api/v1/cvs/import/preview/",
            {"file": self.upload(b"not a pdf")},
            format="multipart",
        )
        self.assertEqual(invalid.status_code, 400)

    def test_import_preview_rejects_scanned_oversized_and_too_many_pages(self):
        scanned = self.client.post(
            "/api/v1/cvs/import/preview/",
            {"file": self.upload(make_text_pdf(""))},
            format="multipart",
        )
        self.assertEqual(scanned.status_code, 422)
        self.assertIn("Aucun texte", scanned.data["detail"])

        with self.settings(CV_IMPORT_MAX_BYTES=10):
            oversized = self.client.post(
                "/api/v1/cvs/import/preview/",
                {"file": self.upload(make_text_pdf("Awa Kone"))},
                format="multipart",
            )
        self.assertEqual(oversized.status_code, 400)

        with self.settings(CV_IMPORT_MAX_PAGES=1):
            too_many_pages = self.client.post(
                "/api/v1/cvs/import/preview/",
                {"file": self.upload(make_text_pdf("Awa Kone", pages=2))},
                format="multipart",
            )
        self.assertEqual(too_many_pages.status_code, 422)

    def test_import_preview_caps_extracted_text_and_rejects_encrypted_pdfs(self):
        with self.settings(CV_IMPORT_MAX_TEXT_CHARS=20):
            truncated = self.client.post(
                "/api/v1/cvs/import/preview/",
                {"file": self.upload(make_text_pdf("Awa Kone\nProfil\nUn texte de CV assez long pour dépasser la limite."))},
                format="multipart",
            )
        self.assertEqual(truncated.status_code, 200, truncated.data)
        self.assertLessEqual(len(truncated.data["raw_text"]), 20)
        self.assertTrue(any("tronqué" in warning for warning in truncated.data["warnings"]))

        output = BytesIO()
        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)
        writer.encrypt("secret")
        writer.write(output)
        encrypted = self.client.post(
            "/api/v1/cvs/import/preview/",
            {"file": self.upload(output.getvalue())},
            format="multipart",
        )
        self.assertEqual(encrypted.status_code, 422)
        self.assertIn("mot de passe", encrypted.data["detail"])

    def test_import_preview_is_rate_limited(self):
        pdf = make_text_pdf("Awa Kone")
        statuses = [
            self.client.post(
                "/api/v1/cvs/import/preview/",
                {"file": self.upload(pdf)},
                format="multipart",
            ).status_code
            for _ in range(6)
        ]
        self.assertEqual(statuses, [200, 200, 200, 200, 200, 429])
