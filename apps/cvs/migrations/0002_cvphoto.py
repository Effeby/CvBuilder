import django.db.models.deletion
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("cvs", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="CVPhoto",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("image", models.ImageField(upload_to="cv/photos/")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "cv",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="photo",
                        to="cvs.cv",
                    ),
                ),
            ],
        ),
    ]
