import re
import unicodedata

from django.conf import settings
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from .sections import validate_data

EMAIL_PATTERN = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)
URL_PATTERN = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
PHONE_PATTERN = re.compile(r"(?<!\w)\+?\d[\d\s().-]{5,}\d(?!\w)")
DATE_PATTERN = re.compile(r"(?<!\d)(?:19|20)\d{2}(?:-(?:0[1-9]|1[0-2]))?(?!\d)")
BULLET_PREFIX = re.compile(r"^\s*(?:[•●▪◦*-]|\d+[.)])\s*")

SECTION_ALIASES = {
    "summary": ("profil", "resume", "summary", "profile", "about me", "a propos"),
    "experiences": (
        "experience",
        "experiences",
        "experience professionnelle",
        "experiences professionnelles",
        "work experience",
        "professional experience",
        "employment history",
    ),
    "education": ("formation", "formations", "education", "academic background"),
    "skills": ("competence", "competences", "skills", "technical skills"),
    "languages": ("langue", "langues", "language", "languages"),
    "certifications": ("certification", "certifications"),
    "projects": ("projet", "projets", "project", "projects"),
}


class PdfImportError(Exception):
    pass


def _normalize_heading(value):
    normalized = unicodedata.normalize("NFKD", value.casefold())
    without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9]+", " ", without_accents).strip()


HEADING_LOOKUP = {
    _normalize_heading(alias): section
    for section, aliases in SECTION_ALIASES.items()
    for alias in aliases
}


def _clean_line(value):
    return re.sub(r"\s+", " ", value.replace("\x00", "")).strip()


def _find_heading(line):
    section = HEADING_LOOKUP.get(_normalize_heading(line))
    if section:
        return section, ""
    if ":" in line:
        label, remainder = line.split(":", 1)
        section = HEADING_LOOKUP.get(_normalize_heading(label))
        if section:
            return section, _clean_line(remainder)
    return None, ""


def _split_sections(text):
    sections = {name: [] for name in SECTION_ALIASES}
    preamble = []
    current = None
    for raw_line in text.replace("\f", "\n").splitlines():
        line = _clean_line(raw_line)
        if not line:
            target = sections[current] if current else preamble
            if target and target[-1] != "":
                target.append("")
            continue
        heading, remainder = _find_heading(line)
        if heading:
            current = heading
            if remainder:
                sections[current].append(remainder)
            continue
        (sections[current] if current else preamble).append(line)
    return preamble, sections


def _plain_lines(lines):
    return [_clean_line(line) for line in lines if _clean_line(line)]


def _paragraphs(lines):
    blocks = []
    current = []
    for line in lines:
        clean = _clean_line(line)
        if not clean:
            if current:
                blocks.append(current)
                current = []
            continue
        current.append(BULLET_PREFIX.sub("", clean).strip())
    if current:
        blocks.append(current)
    return blocks


def _bounded(value, limit):
    return value[:limit].strip()


def _date_values(value):
    return list(dict.fromkeys(DATE_PATTERN.findall(value)))


def _experience_items(lines):
    items = []
    for block in _paragraphs(lines)[:30]:
        first = block[0]
        role_company = re.split(r"\s+(?:[-–—|])\s+", first, maxsplit=1)
        role = _bounded(role_company[0], 120)
        company = _bounded(role_company[1], 120) if len(role_company) > 1 else ""
        dates = _date_values(" ".join(block))
        lowered = " ".join(block).casefold()
        current = any(token in lowered for token in ("present", "current", "aujourd'hui", "actuellement", "en cours"))
        bullets = [_bounded(line, 500) for line in block[1:16] if line.strip()]
        items.append(
            {
                "role": role or "Expérience importée",
                "company": company,
                "start": dates[0] if dates else "",
                "end": "" if current or len(dates) < 2 else dates[1],
                "current": current,
                "bullets": bullets,
            }
        )
    return items


def _education_items(lines):
    items = []
    for block in _paragraphs(lines)[:30]:
        dates = _date_values(" ".join(block))
        items.append(
            {
                "school": _bounded(block[0], 120),
                "degree": _bounded(block[1], 120) if len(block) > 1 else "",
                "field": "",
                "start": dates[0] if dates else "",
                "end": dates[1] if len(dates) > 1 else "",
                "description": _bounded(" ".join(block[2:]), 500),
            }
        )
    return items


def _skill_items(lines):
    values = []
    for line in _plain_lines(lines):
        values.extend(part.strip(" •●▪◦-*") for part in re.split(r"[,;|]", line))
    unique = list(dict.fromkeys(value[:60] for value in values if value))
    return [{"group": "Compétences importées", "items": unique[:30]}] if unique else []


def _language_items(lines):
    items = []
    for line in _plain_lines(lines)[:15]:
        parts = re.split(r"\s*[:–—-]\s*", line, maxsplit=1)
        items.append(
            {
                "name": _bounded(parts[0], 60),
                "level": _bounded(parts[1], 40) if len(parts) > 1 else "",
            }
        )
    return items


def _certification_items(lines):
    items = []
    for line in _plain_lines(lines)[:30]:
        dates = _date_values(line)
        items.append(
            {
                "name": _bounded(DATE_PATTERN.sub("", line).strip(" ,;:-"), 120) or _bounded(line, 120),
                "issuer": "",
                "year": dates[0] if dates else "",
            }
        )
    return items


def _project_items(lines):
    return [
        {
            "name": _bounded(block[0], 120),
            "description": _bounded(" ".join(block[1:]), 500),
        }
        for block in _paragraphs(lines)[:30]
    ]


def _extract_basics(text, preamble):
    candidates = []
    for line in _plain_lines(preamble):
        normalized = _normalize_heading(line)
        if normalized in {"cv", "curriculum vitae", "resume"}:
            continue
        if EMAIL_PATTERN.search(line) or URL_PATTERN.search(line):
            continue
        digits = re.sub(r"\D", "", line)
        if len(digits) >= 7:
            continue
        candidates.append(line)
    urls = [match.rstrip(".,;:!?)]}") for match in URL_PATTERN.findall(text)]
    linkedin = next((url for url in urls if "linkedin.com" in url.casefold()), "")
    website = next((url for url in urls if "linkedin.com" not in url.casefold()), "")
    phone = ""
    for line in text.splitlines():
        match = PHONE_PATTERN.search(line)
        if match and not _date_values(match.group(0)):
            digits = re.sub(r"\D", "", match.group(0))
            if 7 <= len(digits) <= 15:
                phone = _bounded(match.group(0), 40)
                break
    email = EMAIL_PATTERN.search(text)
    return {
        "name": _bounded(candidates[0], 120) if candidates else "",
        "title": _bounded(candidates[1], 120) if len(candidates) > 1 else "",
        "email": email.group(0)[:254] if email else "",
        "phone": phone,
        "website": _bounded(website, 200),
        "linkedin": _bounded(linkedin, 200),
    }


def _parse_cv_text(text):
    preamble, sections = _split_sections(text)
    data = {"basics": _extract_basics(text, preamble)}
    summary = _bounded(" ".join(_plain_lines(sections["summary"])), 2000)
    if summary:
        data["summary"] = summary
    for section, parser in (
        ("experiences", _experience_items),
        ("education", _education_items),
        ("skills", _skill_items),
        ("languages", _language_items),
        ("certifications", _certification_items),
        ("projects", _project_items),
    ):
        value = parser(sections[section])
        if value:
            data[section] = value
    if not any(value for key, value in data.items() if key != "basics") and not any(data["basics"].values()):
        raise PdfImportError("Le PDF contient du texte, mais aucune information de CV n’a été reconnue.")
    return validate_data(data)


def preview_pdf_import(uploaded_file):
    if uploaded_file.size > settings.CV_IMPORT_MAX_BYTES:
        raise PdfImportError("Le PDF dépasse la taille maximale autorisée.")
    uploaded_file.seek(0)
    if uploaded_file.read(5) != b"%PDF-":
        raise PdfImportError("Le fichier envoyé n’est pas un PDF valide.")
    uploaded_file.seek(0)

    try:
        reader = PdfReader(uploaded_file, strict=True)
        if reader.is_encrypted:
            raise PdfImportError("Les PDF protégés par mot de passe ne sont pas pris en charge.")
        pages = reader.pages
        if not pages:
            raise PdfImportError("Le PDF ne contient aucune page.")
        if len(pages) > settings.CV_IMPORT_MAX_PAGES:
            raise PdfImportError("Le PDF dépasse le nombre maximal de pages autorisé.")
        chunks = []
        total_chars = 0
        truncated = False
        for page in pages:
            page_text = page.extract_text() or ""
            remaining = settings.CV_IMPORT_MAX_TEXT_CHARS - total_chars
            if len(page_text) > remaining:
                chunks.append(page_text[:remaining])
                truncated = True
                break
            chunks.append(page_text)
            total_chars += len(page_text)
        text = "\n".join(chunks).strip()
    except PdfImportError:
        raise
    except (PyPdfError, OSError, ValueError, EOFError, UnicodeError) as exc:
        raise PdfImportError("Le PDF est illisible ou endommagé.") from exc

    if not text:
        raise PdfImportError("Aucun texte n’a été extrait. Les PDF scannés nécessitent une fonction OCR.")

    data = _parse_cv_text(text)
    warnings = ["Extraction automatique indicative : vérifiez et corrigez les champs avant de créer le CV."]
    if truncated:
        warnings.append("Le texte a été tronqué pour respecter la limite de taille d’extraction.")
    return {"data": data, "raw_text": text, "warnings": warnings}
