# CV Builder API

API Django/DRF pour la création de CV, la sélection de modèles, la prévisualisation HTML/PDF
et l'import de CV PDF. Elle fournit également les pages web utilisées pour tester
graphiquement les endpoints.

## Fonctionnalités

- Authentification JWT avec vérification de l'adresse e-mail
- Catalogue de modèles publiés avec catégories
- Création, modification, duplication, renommage et corbeille des CV
- Prévisualisation HTML en temps réel
- Téléchargement PDF
- Upload de photo utilisateur
- Import assisté d'un CV PDF

## Installation locale

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py seed_demo
python manage.py runserver
```

Le fichier `.env` doit contenir un `SECRET_KEY`, les identifiants Gmail et les origines CORS.
Ne versionnez jamais `.env`, `db.sqlite3` ou les fichiers présents dans `media/`.

## Endpoints principaux

- Authentification : `/api/v1/auth/...`
- Profil : `/api/v1/me/`
- Modèles : `/api/v1/templates/`
- CV : `/api/v1/cvs/`
- Prévisualisation : `/api/v1/cvs/{id}/preview/`
- PDF : `/api/v1/cvs/{id}/pdf/`
- Photo : `/api/v1/cvs/{id}/photo/`
- Documentation Swagger : `/api/docs/`

## Validation

```powershell
python manage.py check
python manage.py test
```
