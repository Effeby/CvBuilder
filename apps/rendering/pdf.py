from io import BytesIO

from django.conf import settings
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from xhtml2pdf import pisa

from .engine import RenderError, render_cv_html


class PdfError(Exception):
    pass


def _local_resources_only(uri, rel):
    if uri.startswith("data:"):
        return uri
    raise PdfError("Les ressources externes sont interdites dans un export PDF.")


def render_cv_pdf(cv):
    max_pages = getattr(settings, "CV_MAX_PDF_PAGES", 20)
    if max_pages < 1:
        raise PdfError("La limite de pages doit être supérieure à zéro.")
    html = render_cv_html(cv, allow_external_resources=True)
    output = BytesIO()
    try:
        result = pisa.CreatePDF(
            src=html,
            dest=output,
            encoding="utf-8",
            link_callback=_local_resources_only,
        )
        if result.err:
            raise PdfError("Le document PDF n'a pas pu être généré.")
        pdf = output.getvalue()
        if not pdf.startswith(b"%PDF"):
            raise PdfError("Le document PDF généré est invalide.")
        page_count = len(PdfReader(BytesIO(pdf)).pages)
    except (OSError, ValueError, TypeError, PdfReadError) as exc:
        raise PdfError("Le document PDF n'a pas pu être généré.") from exc
    if page_count > max_pages:
        raise PdfError(f"Le CV dépasse la limite de {max_pages} pages.")
    return pdf
