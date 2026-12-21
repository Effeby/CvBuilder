SAMPLE_DATA = {
    "basics": {
        "name": "Prénom Nom",
        "title": "Product designer",
        "email": "prenom@example.com",
        "phone": "+225 00 00 00 00",
        "location": "Abidjan, Côte d’Ivoire",
        "website": "https://example.com",
    },
    "summary": "Designer orienté produit, je transforme les besoins utilisateurs en expériences simples et accessibles.",
    "experiences": [
        {
            "role": "Product designer",
            "company": "Studio Exemple",
            "location": "Abidjan",
            "start": "2022-03",
            "end": "",
            "current": True,
            "bullets": ["Conception d’expériences web et mobile.", "Collaboration avec les équipes produit et ingénierie."],
        }
    ],
    "education": [
        {
            "school": "École supérieure de design",
            "degree": "Licence",
            "field": "Design numérique",
            "start": "2018",
            "end": "2021",
            "description": "",
        }
    ],
    "skills": [{"group": "Design", "items": ["Figma", "Prototypage", "Recherche utilisateur"]}],
    "languages": [{"name": "Français", "level": "Courant"}],
    "certifications": [{"name": "UX Design", "issuer": "Exemple Academy", "year": "2022"}],
    "projects": [{"name": "Application mobile", "description": "Refonte du parcours de réservation."}],
}


def render_sample_cv(version, language="fr"):
    from apps.cvs.models import CV

    return CV(
        title="Aperçu du modèle",
        language=language,
        template_version=version,
        data=SAMPLE_DATA,
        settings=version.default_settings,
    )


def render_sample_html(version, language="fr"):
    from .engine import render_cv_html

    return render_cv_html(render_sample_cv(version, language))
